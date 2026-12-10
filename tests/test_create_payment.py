import asyncio
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import create_autospec, patch
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.entities.payment import PaymentStatus
from app.core.exceptions import WebhookDeliveryError
from app.core.interfaces.payment_gateway import PaymentGateway
from app.core.interfaces.webhook_sender import WebhookSender
from app.core.use_cases.process_payment import ProcessPayment
from app.external.api import create_app
from app.external.postgres.models import OutboxRow, PaymentRow
from app.external.postgres.repositories import (
    PostgresOutboxRepository,
    PostgresPaymentProcessingRepository,
)

BODY = {
    "amount": "10.00",
    "currency": "RUB",
    "description": "Integration test",
    "metadata": {"order_id": 123},
    "webhook_url": "https://example.com/webhook",
}


class CreatePaymentTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        app = create_app()
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(
            AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            )
        )
        self.engine = create_async_engine(os.environ["DATABASE_URL"])
        self.addAsyncCleanup(self.engine.dispose)
        self.key = str(uuid4())
        self.headers = {"X-API-Key": os.environ["API_KEY"], "Idempotency-Key": self.key}

    async def test_concurrent_replays_create_only_one_payment_and_event(self) -> None:
        responses = await asyncio.gather(
            *(
                self.client.post("/api/v1/payments", json=BODY, headers=self.headers)
                for _ in range(12)
            )
        )
        first = responses[0].json()
        for response in responses:
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(response.json(), first)
        self.assertEqual(first["status"], "pending")

        async with self.engine.connect() as connection:
            count = await connection.scalar(
                select(func.count())
                .select_from(PaymentRow)
                .where(PaymentRow.idempotency_key == self.key)
            )
            self.assertEqual(count, 1)
            event_types = await connection.scalars(
                select(OutboxRow.event_type).where(
                    OutboxRow.payment_id == UUID(first["payment_id"])
                )
            )
            self.assertEqual(event_types.all(), ["payments.new"])

        conflict = await self.client.post(
            "/api/v1/payments", json={**BODY, "amount": "11.00"}, headers=self.headers
        )
        self.assertEqual(conflict.status_code, 409)

    async def test_outbox_failure_rolls_back_payment(self) -> None:
        with patch.object(
            PostgresOutboxRepository, "add_event", side_effect=RuntimeError
        ):
            response = await self.client.post(
                "/api/v1/payments", json=BODY, headers=self.headers
            )
        self.assertEqual(response.status_code, 500, response.text)

        async with self.engine.connect() as connection:
            payment_id = await connection.scalar(
                select(PaymentRow.id).where(PaymentRow.idempotency_key == self.key)
            )
            self.assertIsNone(payment_id)

        retry = await self.client.post(
            "/api/v1/payments", json=BODY, headers=self.headers
        )
        self.assertEqual(retry.status_code, 202, retry.text)

    async def test_required_headers(self) -> None:
        missing_api_key = await self.client.post(
            "/api/v1/payments", json=BODY, headers={"Idempotency-Key": self.key}
        )
        self.assertEqual(missing_api_key.status_code, 401)
        missing_idempotency_key = await self.client.post(
            "/api/v1/payments", json=BODY, headers={"X-API-Key": os.environ["API_KEY"]}
        )
        self.assertEqual(missing_idempotency_key.status_code, 422)

    async def test_get_payment(self) -> None:
        created = await self.client.post(
            "/api/v1/payments", headers=self.headers, json=BODY
        )
        self.assertEqual(created.status_code, 202, created.text)
        acceptance = created.json()
        response = await self.client.get(
            f"/api/v1/payments/{acceptance['payment_id']}",
            headers={"X-API-Key": os.environ["API_KEY"]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {
                **BODY,
                **acceptance,
                "status": "pending",
                "processed_at": None,
                "idempotency_key": self.key,
            },
        )

    async def test_get_unknown_payment_requires_authentication(self) -> None:
        path = f"/api/v1/payments/{uuid4()}"
        self.assertEqual((await self.client.get(path)).status_code, 401)
        response = await self.client.get(
            path, headers={"X-API-Key": os.environ["API_KEY"]}
        )
        self.assertEqual(response.status_code, 404)

    async def test_redelivered_payment_uses_stored_result(self) -> None:
        for status in (PaymentStatus.SUCCEEDED, PaymentStatus.FAILED):
            headers = {**self.headers, "Idempotency-Key": str(uuid4())}
            created = await self.client.post(
                "/api/v1/payments", json=BODY, headers=headers
            )
            payment_id = UUID(created.json()["payment_id"])
            repo = PostgresPaymentProcessingRepository(async_sessionmaker(self.engine))
            gateway = create_autospec(PaymentGateway, instance=True)
            gateway.process.return_value = status
            sender = create_autospec(WebhookSender, instance=True)
            use_case = ProcessPayment(repo, gateway, sender)
            event_id = uuid4()

            sender.send.side_effect = WebhookDeliveryError("HTTP 503")
            with self.assertRaises(WebhookDeliveryError):
                await use_case.execute(payment_id, event_id)
            sender.send.assert_awaited_once()
            result = await repo.get_by_id(payment_id)
            sender.send.side_effect = None
            replay = await use_case.execute(payment_id, event_id)

            self.assertEqual(result.status, status)
            self.assertIsNotNone(result.processed_at)
            self.assertEqual(result, replay)
            gateway.process.assert_awaited_once()
            sender.send.assert_awaited_with(event_id, result)
            competing = (
                PaymentStatus.FAILED
                if status == PaymentStatus.SUCCEEDED
                else PaymentStatus.SUCCEEDED
            )
            self.assertEqual(
                await repo.finish_if_pending(payment_id, competing), result
            )

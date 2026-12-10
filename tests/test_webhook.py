from datetime import UTC, datetime
from decimal import Decimal
from unittest import IsolatedAsyncioTestCase
from unittest.mock import call, patch
from uuid import uuid4

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.core.entities.payment import Currency, PaymentDetails, PaymentStatus
from app.core.exceptions import WebhookDeliveryError
from app.external.webhook import HttpWebhookSender, public_socket


class WebhookTest(IsolatedAsyncioTestCase):
    async def test_http_retries_preserve_payload_and_restricted_address_is_blocked(
        self,
    ) -> None:
        received = []
        statuses = iter((503, 204, 503, 503, 503))

        async def callback(request: web.Request) -> web.Response:
            received.append(await request.json())
            return web.Response(status=next(statuses))

        app = web.Application()
        app.router.add_post("/callback", callback)
        async with TestServer(app) as server:
            event_id = uuid4()
            now = datetime.now(UTC)
            payment = PaymentDetails(
                payment_id=uuid4(),
                amount=Decimal(10),
                currency=Currency.RUB,
                description="test",
                metadata={},
                status=PaymentStatus.SUCCEEDED,
                idempotency_key="test",
                webhook_url=str(server.make_url("/callback")),
                created_at=now,
                processed_at=now,
            )
            async with aiohttp.ClientSession() as local_client:
                sender = HttpWebhookSender(local_client)
                with patch("app.external.webhook.sleep") as backoff:
                    await sender.send(event_id, payment)
                    backoff.assert_awaited_once_with(1)
                    self.assertEqual(len(received), 2)
                    backoff.reset_mock()
                    with self.assertRaisesRegex(WebhookDeliveryError, "HTTP 503"):
                        await sender.send(event_id, payment)
                    self.assertEqual(backoff.await_args_list, [call(1), call(2)])
            async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(socket_factory=public_socket)
            ) as restricted_client:
                with (
                    self.assertRaises(WebhookDeliveryError),
                    patch("app.external.webhook.sleep"),
                ):
                    await HttpWebhookSender(restricted_client).send(event_id, payment)

        self.assertEqual(
            received,
            [
                {
                    "event_id": str(event_id),
                    "payment_id": str(payment.payment_id),
                    "status": "succeeded",
                    "processed_at": now.isoformat(),
                }
            ]
            * 5,
        )

from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.entities.outbox import OutboxEvent
from app.core.entities.payment import (
    Currency,
    NewPayment,
    PaymentAcceptance,
    PaymentDetails,
    PaymentStatus,
)
from app.core.interfaces.payment_repository import PaymentRegistration
from app.external.postgres.models import OutboxRow, PaymentRow


class PostgresPaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, payment_id: UUID) -> PaymentDetails | None:
        row = await self.session.get(PaymentRow, payment_id)
        if row is None:
            return None
        return PaymentDetails(
            payment_id=row.id,
            amount=row.amount,
            currency=Currency(row.currency),
            description=row.description,
            metadata=row.payment_metadata,
            status=PaymentStatus(row.status),
            idempotency_key=row.idempotency_key,
            webhook_url=row.webhook_url,
            created_at=row.created_at,
            processed_at=row.processed_at,
        )

    async def register_payment(
        self, payment: NewPayment, idempotency_key: str, request_hash: str
    ) -> PaymentRegistration:
        columns = (PaymentRow.id, PaymentRow.created_at, PaymentRow.request_hash)
        statement = (
            insert(PaymentRow)
            .values(
                id=uuid4(),
                amount=payment.amount,
                currency=payment.currency,
                description=payment.description,
                payment_metadata=payment.metadata,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                webhook_url=payment.webhook_url,
            )
            .on_conflict_do_nothing(index_elements=[PaymentRow.idempotency_key])
            .returning(*columns)
        )
        row = (await self.session.execute(statement)).one_or_none()
        created = row is not None
        if row is None:
            # A separate statement sees the winning transaction under READ COMMITTED.
            row = (
                await self.session.execute(
                    select(*columns).where(
                        PaymentRow.idempotency_key == idempotency_key
                    )
                )
            ).one()

        payment_id, created_at, stored_hash = row
        return PaymentRegistration(
            PaymentAcceptance(payment_id=payment_id, created_at=created_at),
            stored_hash,
            created,
        )


class PostgresOutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add_event(self, event: OutboxEvent) -> None:
        self.session.add(
            OutboxRow(
                event_id=event.event_id,
                event_type=event.event_type,
                payment_id=event.payment_id,
            )
        )

from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.entities.event_type import EventType
from app.core.entities.outbox import OutboxEvent
from app.core.entities.payment import (
    Currency,
    NewPayment,
    PaymentAcceptance,
    PaymentDetails,
    PaymentStatus,
)
from app.core.exceptions import PaymentNotFound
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
                event_type=event.event_type.value,
                payment_id=event.payment_id,
            )
        )

    async def claim_next(self) -> OutboxEvent | None:
        event = await self.session.scalar(
            select(OutboxRow)
            .where(
                OutboxRow.published_at.is_(None),
                OutboxRow.available_at <= func.now(),
            )
            .order_by(OutboxRow.available_at, OutboxRow.event_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if event is None:
            return None
        return OutboxEvent(
            event.event_id, EventType(event.event_type), event.payment_id
        )

    async def mark_published(self, event_id: UUID) -> None:
        await self.session.execute(
            update(OutboxRow)
            .where(OutboxRow.event_id == event_id)
            .values(published_at=func.now())
        )


class PostgresPaymentProcessingRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def get_by_id(self, payment_id: UUID) -> PaymentDetails | None:
        async with self.sessions() as session:
            return await PostgresPaymentRepository(session).get_by_id(payment_id)

    async def finish_if_pending(
        self, payment_id: UUID, status: PaymentStatus
    ) -> PaymentDetails:
        async with self.sessions.begin() as session:
            await session.execute(
                update(PaymentRow)
                .where(
                    PaymentRow.id == payment_id,
                    PaymentRow.status == PaymentStatus.PENDING,
                )
                .values(status=status, processed_at=func.now())
            )
            payment = await PostgresPaymentRepository(session).get_by_id(payment_id)
            if payment is None:
                raise PaymentNotFound(payment_id)
            return payment

from uuid import uuid4

from app.core.entities.outbox import OutboxEvent
from app.core.entities.payment import NewPayment, PaymentAcceptance
from app.core.exceptions import IdempotencyConflict
from app.core.interfaces.outbox_repository import OutboxRepository
from app.core.interfaces.payment_repository import PaymentRepository


class CreatePayment:
    def __init__(self, payments: PaymentRepository, outbox: OutboxRepository) -> None:
        self.payments = payments
        self.outbox = outbox

    async def execute(
        self, payment: NewPayment, idempotency_key: str
    ) -> PaymentAcceptance:
        request_hash = payment.request_fingerprint()

        registration = await self.payments.register_payment(
            payment, idempotency_key, request_hash
        )
        if registration.request_hash != request_hash:
            raise IdempotencyConflict
        if registration.created:
            await self.outbox.add_event(
                OutboxEvent(
                    event_id=uuid4(),
                    event_type="payments.new",
                    payment_id=registration.acceptance.payment_id,
                )
            )

        return registration.acceptance

from uuid import UUID

from app.core.entities.payment import PaymentDetails, PaymentStatus
from app.core.exceptions import PaymentNotFound
from app.core.interfaces.payment_gateway import PaymentGateway
from app.core.interfaces.payment_processing_repository import (
    PaymentProcessingRepository,
)
from app.core.interfaces.webhook_sender import WebhookSender


class ProcessPayment:
    def __init__(
        self,
        payments: PaymentProcessingRepository,
        gateway: PaymentGateway,
        webhooks: WebhookSender,
    ) -> None:
        self.payments = payments
        self.gateway = gateway
        self.webhooks = webhooks

    async def execute(self, payment_id: UUID, event_id: UUID) -> PaymentDetails:
        payment = await self.payments.get_by_id(payment_id)
        if payment is None:
            raise PaymentNotFound(payment_id)
        if payment.status == PaymentStatus.PENDING:
            status = await self.gateway.process(payment)
            payment = await self.payments.finish_if_pending(payment_id, status)

        await self.webhooks.send(event_id, payment)
        return payment

from uuid import UUID

from app.core.entities.payment import PaymentDetails
from app.core.exceptions import PaymentNotFound
from app.core.interfaces.payment_repository import PaymentRepository


class GetPayment:
    def __init__(self, payments: PaymentRepository) -> None:
        self.payments = payments

    async def execute(self, payment_id: UUID) -> PaymentDetails:
        payment = await self.payments.get_by_id(payment_id)
        if payment is None:
            raise PaymentNotFound(payment_id)
        return payment

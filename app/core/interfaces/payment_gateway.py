from typing import Protocol

from app.core.entities.payment import PaymentDetails, PaymentStatus


class PaymentGateway(Protocol):
    async def process(self, payment: PaymentDetails) -> PaymentStatus: ...

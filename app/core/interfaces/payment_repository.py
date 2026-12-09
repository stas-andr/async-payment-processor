from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.core.entities.payment import NewPayment, PaymentAcceptance, PaymentDetails


@dataclass(frozen=True)
class PaymentRegistration:
    acceptance: PaymentAcceptance
    request_hash: str
    created: bool


class PaymentRepository(Protocol):
    async def register_payment(
        self, payment: NewPayment, idempotency_key: str, request_hash: str
    ) -> PaymentRegistration: ...

    async def get_by_id(self, payment_id: UUID) -> PaymentDetails | None: ...

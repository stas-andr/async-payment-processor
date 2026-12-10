from typing import Protocol
from uuid import UUID

from app.core.entities.payment import PaymentDetails, PaymentStatus


class PaymentProcessingRepository(Protocol):
    async def get_by_id(self, payment_id: UUID) -> PaymentDetails | None: ...

    async def finish_if_pending(
        self, payment_id: UUID, status: PaymentStatus
    ) -> PaymentDetails: ...

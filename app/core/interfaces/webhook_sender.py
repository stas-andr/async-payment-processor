from typing import Protocol
from uuid import UUID

from app.core.entities.payment import PaymentDetails


class WebhookSender(Protocol):
    async def send(self, event_id: UUID, payment: PaymentDetails) -> None: ...

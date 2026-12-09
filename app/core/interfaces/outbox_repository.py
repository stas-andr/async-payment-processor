from typing import Protocol
from uuid import UUID

from app.core.entities.outbox import OutboxEvent


class OutboxRepository(Protocol):
    async def add_event(self, event: OutboxEvent) -> None: ...

    async def claim_next(self) -> OutboxEvent | None: ...

    async def mark_published(self, event_id: UUID) -> None: ...

from typing import Protocol

from app.core.entities.outbox import OutboxEvent


class OutboxRepository(Protocol):
    async def add_event(self, event: OutboxEvent) -> None: ...

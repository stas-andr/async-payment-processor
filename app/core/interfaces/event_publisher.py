from typing import Protocol

from app.core.entities.outbox import OutboxEvent


class EventPublisher(Protocol):
    async def publish(self, event: OutboxEvent) -> None:
        """Return after the broker confirms delivery to the queue."""
        ...

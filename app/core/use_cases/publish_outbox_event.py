from app.core.interfaces.event_publisher import EventPublisher
from app.core.interfaces.outbox_repository import OutboxRepository


class PublishOutboxEvent:
    def __init__(self, outbox: OutboxRepository, publisher: EventPublisher) -> None:
        self.outbox = outbox
        self.publisher = publisher

    async def execute(self) -> bool:
        event = await self.outbox.claim_next()
        if event is None:
            return False

        await self.publisher.publish(event)
        await self.outbox.mark_published(event.event_id)
        return True

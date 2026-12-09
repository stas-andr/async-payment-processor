from unittest import IsolatedAsyncioTestCase
from unittest.mock import create_autospec
from uuid import uuid4

from app.core.entities.outbox import OutboxEvent
from app.core.interfaces.event_publisher import EventPublisher
from app.core.interfaces.outbox_repository import OutboxRepository
from app.core.use_cases.publish_outbox_event import PublishOutboxEvent


class PublishOutboxEventTest(IsolatedAsyncioTestCase):
    async def test_publish_failure_leaves_event_unpublished(self) -> None:
        event = OutboxEvent.payment_created(uuid4())
        outbox = create_autospec(OutboxRepository, instance=True)
        outbox.claim_next.return_value = event
        publisher = create_autospec(EventPublisher, instance=True)
        publisher.publish.side_effect = ConnectionError("Broker unavailable")

        with self.assertRaises(ConnectionError):
            await PublishOutboxEvent(outbox, publisher).execute()

        publisher.publish.assert_awaited_once_with(event)
        outbox.mark_published.assert_not_called()

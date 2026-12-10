from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, call, patch
from uuid import uuid4

from aio_pika.exceptions import AMQPException
from pamqp.commands import Basic

from app.core.exceptions import WebhookDeliveryError
from app.external.consumer import PAYMENT_DLQ, PaymentCreatedMessage, handle_delivery


class ConsumerTest(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        event = PaymentCreatedMessage(payment_id=uuid4(), event_id=uuid4())
        self.message = Mock(
            body=event.model_dump_json().encode(),
            message_id=str(event.event_id),
            content_type="application/json",
        )
        self.process = AsyncMock()
        self.broker = AsyncMock()
        self.broker.publish.return_value = Basic.Ack()
        self.sleep = self.enterContext(patch("app.external.consumer.sleep"))

    async def test_transient_error_recovers(self) -> None:
        self.process.execute.side_effect = [ConnectionError(), None]
        await handle_delivery(self.message, self.process, self.broker)
        self.sleep.assert_awaited_once_with(1)
        self.assertEqual(self.process.execute.await_count, 2)
        self.broker.publish.assert_not_called()

    async def test_processing_failure_goes_to_dlq_after_three_attempts(self) -> None:
        self.process.execute.side_effect = ConnectionError
        await handle_delivery(self.message, self.process, self.broker)
        self.assertEqual(self.process.execute.await_count, 3)
        self.assertEqual(self.sleep.await_args_list, [call(1), call(2)])
        self.broker.publish.assert_awaited_once()
        published = self.broker.publish.await_args
        self.assertEqual(published.args[0], self.message.body)
        self.assertEqual(published.kwargs["queue"], PAYMENT_DLQ)
        self.assertEqual(published.kwargs["message_id"], self.message.message_id)

    async def test_webhook_exhaustion_does_not_restart_processing(self) -> None:
        self.process.execute.side_effect = WebhookDeliveryError
        await handle_delivery(self.message, self.process, self.broker)
        self.process.execute.assert_awaited_once()
        self.sleep.assert_not_called()
        self.broker.publish.assert_awaited_once()

    async def test_missing_dlq_confirm_propagates_to_broker(self) -> None:
        self.message.body = b"invalid JSON"
        self.broker.publish.return_value = None
        with self.assertRaises(AMQPException):
            await handle_delivery(self.message, self.process, self.broker)
        self.process.execute.assert_not_called()
        self.broker.publish.assert_awaited_once()

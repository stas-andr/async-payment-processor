import json

import aio_pika
from aio_pika.abc import AbstractExchange
from aio_pika.exceptions import AMQPException
from pamqp.commands import Basic

from app.core.entities.event_type import EventType
from app.core.entities.outbox import OutboxEvent

PAYMENTS_NEW_QUEUE = "payments.new"
QUEUE_BY_EVENT_TYPE = {EventType.PAYMENT_CREATED: PAYMENTS_NEW_QUEUE}


class RabbitEventPublisher:
    def __init__(self, exchange: AbstractExchange) -> None:
        self.exchange = exchange

    async def publish(self, event: OutboxEvent) -> None:
        event_id = str(event.event_id)
        body = {
            "event_id": event_id,
            "event_type": event.event_type.value,
            "payment_id": str(event.payment_id),
        }
        confirmation = await self.exchange.publish(
            aio_pika.Message(
                json.dumps(body).encode(),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=event_id,
                type=event.event_type.value,
            ),
            routing_key=QUEUE_BY_EVENT_TYPE[event.event_type],
            mandatory=True,
            timeout=5,
        )
        if not isinstance(confirmation, Basic.Ack):
            raise AMQPException(f"Missing publisher confirm for event {event_id}")

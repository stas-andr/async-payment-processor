import asyncio
import logging
import os
from asyncio import sleep
from uuid import UUID

import aiohttp
from aio_pika.exceptions import AMQPException
from faststream import AckPolicy, FastStream
from faststream.rabbit import Channel, RabbitBroker, RabbitMessage, RabbitQueue
from pamqp.commands import Basic
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.exceptions import WebhookDeliveryError
from app.core.use_cases.process_payment import ProcessPayment
from app.external.payment_gateway import SimulatedPaymentGateway
from app.external.postgres.repositories import PostgresPaymentProcessingRepository
from app.external.rabbitmq import PAYMENTS_NEW_QUEUE
from app.external.webhook import HttpWebhookSender, public_socket

logger = logging.getLogger(__name__)
PAYMENT_DLQ = RabbitQueue("payments.new.dlq", durable=True)
MAX_ATTEMPTS = 3


class PaymentCreatedMessage(BaseModel):
    event_id: UUID
    payment_id: UUID


async def send_to_dlq(
    broker: RabbitBroker, message: RabbitMessage, reason: str
) -> None:
    await broker.declare_queue(PAYMENT_DLQ)
    confirmation = await broker.publish(
        message.body,
        queue=PAYMENT_DLQ,
        persist=True,
        message_id=message.message_id,
        content_type=message.content_type,
        headers={"reason": reason},
        timeout=5,
    )
    if not isinstance(confirmation, Basic.Ack):
        raise AMQPException("Missing DLQ publisher confirm")


async def handle_delivery(
    message: RabbitMessage, process_payment: ProcessPayment, broker: RabbitBroker
) -> None:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            event = PaymentCreatedMessage.model_validate_json(message.body)
            await process_payment.execute(event.payment_id, event.event_id)
            return
        except WebhookDeliveryError as exc:
            # The HTTP adapter has already exhausted its own attempts.
            await send_to_dlq(broker, message, str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - Bound retries for all handler failures.
            logger.warning(
                "Payment message %s failed on attempt %s: %s",
                message.message_id,
                attempt,
                type(exc).__name__,
            )
            if attempt == MAX_ATTEMPTS:
                await send_to_dlq(broker, message, type(exc).__name__)
                return
            await sleep(2 ** (attempt - 1))


async def run() -> None:
    broker = RabbitBroker(
        os.environ["RABBITMQ_URL"], default_channel=Channel(on_return_raises=True)
    )
    engine = create_async_engine(os.environ["DATABASE_URL"])
    client = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(socket_factory=public_socket),
        timeout=aiohttp.ClientTimeout(total=5),
        cookie_jar=aiohttp.DummyCookieJar(),
        auto_decompress=False,
    )
    process_payment = ProcessPayment(
        PostgresPaymentProcessingRepository(async_sessionmaker(engine)),
        SimulatedPaymentGateway(),
        HttpWebhookSender(client),
    )

    @broker.subscriber(
        RabbitQueue(PAYMENTS_NEW_QUEUE, durable=True),
        decoder=lambda message: message.body,
        ack_policy=AckPolicy.NACK_ON_ERROR,
        no_reply=True,
    )
    async def handle_payment(message: RabbitMessage) -> None:
        await handle_delivery(message, process_payment, broker)

    try:
        await FastStream(broker).run()
    finally:
        await client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())

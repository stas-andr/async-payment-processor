import asyncio
import os
from uuid import UUID

import aiohttp
from aio_pika.exceptions import AMQPException
from faststream import AckPolicy, FastStream
from faststream.rabbit import Channel, RabbitBroker, RabbitQueue
from pamqp.commands import Basic
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.exceptions import WebhookDeliveryError
from app.core.use_cases.process_payment import ProcessPayment
from app.external.payment_gateway import SimulatedPaymentGateway
from app.external.postgres.repositories import PostgresPaymentProcessingRepository
from app.external.rabbitmq import PAYMENTS_NEW_QUEUE
from app.external.webhook import HttpWebhookSender, public_socket


class PaymentCreatedMessage(BaseModel):
    event_id: UUID
    payment_id: UUID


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
        ack_policy=AckPolicy.NACK_ON_ERROR,
        no_reply=True,
    )
    async def handle_payment(message: PaymentCreatedMessage) -> None:
        try:
            await process_payment.execute(message.payment_id, message.event_id)
        except WebhookDeliveryError as exc:
            queue = RabbitQueue("payments.new.dlq", durable=True)
            await broker.declare_queue(queue)
            confirmation = await broker.publish(
                message.model_dump(mode="json"),
                queue=queue,
                persist=True,
                message_id=str(message.event_id),
                headers={"reason": str(exc)},
                timeout=5,
            )
            if not isinstance(confirmation, Basic.Ack):
                raise AMQPException("Missing DLQ publisher confirm") from exc

    try:
        await FastStream(broker).run()
    finally:
        await client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())

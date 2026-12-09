import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aio_pika
from aio_pika.exceptions import AMQPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.use_cases.publish_outbox_event import PublishOutboxEvent
from app.external.postgres.repositories import PostgresOutboxRepository
from app.external.rabbitmq import PAYMENTS_NEW_QUEUE, RabbitEventPublisher

logger = logging.getLogger(__name__)


async def wait_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


@asynccontextmanager
async def open_publisher(url: str) -> AsyncIterator[RabbitEventPublisher]:
    async with await aio_pika.connect(url, timeout=5) as connection:
        channel = await connection.channel(
            publisher_confirms=True, on_return_raises=True
        )
        await channel.declare_queue(PAYMENTS_NEW_QUEUE, durable=True, timeout=5)
        yield RabbitEventPublisher(channel.default_exchange)


async def publish_one(
    sessions: async_sessionmaker[AsyncSession], publisher: RabbitEventPublisher
) -> bool:
    async with sessions.begin() as session:
        use_case = PublishOutboxEvent(PostgresOutboxRepository(session), publisher)
        return await use_case.execute()


async def poll_outbox(
    url: str, sessions: async_sessionmaker[AsyncSession], stop: asyncio.Event
) -> None:
    delay = 1
    while not stop.is_set():
        try:
            async with open_publisher(url) as publisher:
                while not stop.is_set():
                    published = await publish_one(sessions, publisher)
                    delay = 1
                    if not published:
                        await wait_or_stop(stop, 0.5)
        except (AMQPException, OSError, SQLAlchemyError) as exc:
            logger.warning("Publisher retry in %ss (%s)", delay, type(exc).__name__)
            await wait_or_stop(stop, delay)
            delay = min(delay * 2, 30)


async def run() -> None:
    rabbitmq_url = os.environ["RABBITMQ_URL"]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        await poll_outbox(rabbitmq_url, async_sessionmaker(engine), stop)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())

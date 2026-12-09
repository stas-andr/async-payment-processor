import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from secrets import compare_digest
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, HttpUrl, JsonValue
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.entities.payment import Currency, NewPayment, PaymentDetails
from app.core.exceptions import IdempotencyConflict, PaymentNotFound
from app.core.use_cases.create_payment import CreatePayment
from app.core.use_cases.get_payment import GetPayment
from app.external.postgres.repositories import (
    PostgresOutboxRepository,
    PostgresPaymentRepository,
)


class CreatePaymentBody(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: Currency
    description: str
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    webhook_url: HttpUrl


class PaymentAccepted(BaseModel):
    payment_id: UUID
    status: Literal["pending"] = "pending"
    created_at: datetime


def create_app() -> FastAPI:
    database_url = os.environ["DATABASE_URL"]
    api_key = os.environ["API_KEY"].encode()
    if not api_key:
        raise ValueError("API_KEY must not be empty")

    engine = create_async_engine(database_url, isolation_level="READ COMMITTED")
    sessions = async_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(title="Async Payment Processor", lifespan=lifespan)

    async def authenticate(
        key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    ) -> None:
        if key is None or not compare_digest(key.encode(), api_key):
            raise HTTPException(status_code=401, detail="Invalid API key")

    @app.post("/api/v1/payments", status_code=202, dependencies=[Depends(authenticate)])
    async def post_payment(
        body: CreatePaymentBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=255)
        ],
    ) -> PaymentAccepted:
        if not idempotency_key.strip():
            raise HTTPException(
                status_code=422, detail="Idempotency-Key must not be blank"
            )
        try:
            async with sessions.begin() as session:
                create_payment = CreatePayment(
                    payments=PostgresPaymentRepository(session),
                    outbox=PostgresOutboxRepository(session),
                )
                acceptance = await create_payment.execute(
                    NewPayment(
                        amount=body.amount,
                        currency=body.currency,
                        description=body.description,
                        metadata=body.metadata,
                        webhook_url=str(body.webhook_url),
                    ),
                    idempotency_key,
                )
        except IdempotencyConflict as exc:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key was used with a different request",
            ) from exc
        return PaymentAccepted(
            payment_id=acceptance.payment_id, created_at=acceptance.created_at
        )

    @app.get("/api/v1/payments/{payment_id}", dependencies=[Depends(authenticate)])
    async def get_payment(payment_id: UUID) -> PaymentDetails:
        async with sessions() as session:
            use_case = GetPayment(PostgresPaymentRepository(session))
            try:
                return await use_case.execute(payment_id)
            except PaymentNotFound as exc:
                raise HTTPException(
                    status_code=404, detail="Payment not found"
                ) from exc

    return app

import asyncio
import random

from app.core.entities.payment import PaymentDetails, PaymentStatus


class SimulatedPaymentGateway:
    async def process(self, payment: PaymentDetails) -> PaymentStatus:
        await asyncio.sleep(random.uniform(2, 5))
        return (
            PaymentStatus.SUCCEEDED if random.random() < 0.9 else PaymentStatus.FAILED
        )

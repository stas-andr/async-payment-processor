from dataclasses import dataclass
from typing import Self
from uuid import UUID, uuid4

from app.core.entities.event_type import EventType


@dataclass(frozen=True)
class OutboxEvent:
    event_id: UUID
    event_type: EventType
    payment_id: UUID

    @classmethod
    def payment_created(cls, payment_id: UUID) -> Self:
        return cls(
            event_id=uuid4(),
            event_type=EventType.PAYMENT_CREATED,
            payment_id=payment_id,
        )

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class OutboxEvent:
    event_id: UUID
    event_type: str
    payment_id: UUID

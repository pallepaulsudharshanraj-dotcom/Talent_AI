"""In-process event bus powering the TalentAI event-driven resume pipeline."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List
import uuid


@dataclass
class PipelineEvent:
    """Immutable event envelope emitted at each stage of resume processing."""

    event_type: str
    correlation_id: str
    payload: Dict[str, Any]
    stage: str
    status: str = "completed"
    duration_ms: float = 0.0
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


EventHandler = Callable[[PipelineEvent, "EventBus"], None]


class EventBus:
    """Pub/sub event dispatcher that routes pipeline stages and records traces."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, List[EventHandler]] = defaultdict(list)
        self._wildcard_subscribers: List[EventHandler] = []
        self.event_history: List[PipelineEvent] = []

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Register a handler for a specific event type or '*' for all events."""
        if event_type == "*":
            self._wildcard_subscribers.append(handler)
        else:
            self._subscribers[event_type].append(handler)

    def publish(self, event: PipelineEvent) -> None:
        """Record an event and invoke all matching subscribers synchronously."""
        self.event_history.append(event)
        for handler in self._wildcard_subscribers:
            handler(event, self)
        for handler in self._subscribers.get(event.event_type, []):
            handler(event, self)

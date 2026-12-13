"""Async publish/subscribe EventBus (ported from environment/event_bus.py)."""
from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

Handler = Callable[[Dict[str, Any]], Any]


class EventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[str, List[Handler]] = {}
        self._history: List[Dict[str, Any]] = []

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self._subscribers.setdefault(event_type, []).append(handler)

    async def publish(self, event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
        event = {
            "type": event_type,
            "data": data,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "timestamp_ms": int(datetime.now(timezone.utc).timestamp() * 1000),
        }
        self._history.append(event)
        if len(self._history) > 2000:
            self._history.pop(0)
        handlers = list(self._subscribers.get(event_type, [])) + list(self._subscribers.get("*", []))
        for handler in handlers:
            try:
                res = handler(event)
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:  # keep one bad subscriber from breaking the bus
                print(f"[EventBus] Error in handler for {event_type}: {exc}")
        return event

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self._history[-limit:]

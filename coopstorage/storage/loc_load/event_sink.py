"""
Where Storage sends its events.

Storage publishes every event through an EventSink, never to PyPubSub directly, so a
deployment can route events elsewhere (spec 001: a CoopPlatform sink later) while the
library, local runs and tests keep the in-process default.
"""
from typing import Any, Callable, Dict, Protocol

from pubsub import pub

Publisher = Callable[[str, Dict[str, Any]], None]


class EventSink(Protocol):
    def publish(self, topic: str, payload: Dict[str, Any]) -> None: ...


class InProcessEventSink:
    """Publishes to PyPubSub topics, where StorageEventBus and HeatmapTracker listen."""

    def publish(self, topic: str, payload: Dict[str, Any]) -> None:
        pub.sendMessage(topic, payload=payload)


publish_in_process: Publisher = InProcessEventSink().publish

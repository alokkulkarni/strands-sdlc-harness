"""EventRelay (S-09): from ``agent.stream_async`` to an SSE reader through a bounded queue.

The agent never waits for the reader: when the queue is full the oldest progress event is dropped and
counted (the run record and the audit are the durable copy; the console can re-read them).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

_END = object()


def _project(event: dict[str, Any]) -> dict[str, Any] | None:
    """Keep the JSON-safe parts the console shows: text deltas, tool starts, the final stop."""
    if isinstance(event.get("data"), str):
        return {"type": "text", "data": event["data"]}
    tool = event.get("current_tool_use")
    if isinstance(tool, dict) and tool.get("name"):
        return {"type": "tool", "data": {"name": tool["name"], "id": tool.get("toolUseId")}}
    if "result" in event:
        return {"type": "stop", "data": str(getattr(event["result"], "stop_reason", ""))}
    return None


class EventRelay:
    def __init__(self, maxsize: int = 1000) -> None:
        self.queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=maxsize)
        self.dropped = 0

    def _put(self, item: Any) -> None:
        while True:
            try:
                self.queue.put_nowait(item)
                return
            except asyncio.QueueFull:
                self.queue.get_nowait()
                self.dropped += 1

    async def pump(self, stream: AsyncIterator[dict[str, Any]]) -> None:
        try:
            async for event in stream:
                projected = _project(event)
                if projected is not None:
                    self._put(projected)
        finally:
            self._put(_END)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            item = await self.queue.get()
            if item is _END:
                return
            yield item

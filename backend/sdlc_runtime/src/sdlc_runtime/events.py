"""The event relay (S-09; owner 2026-12-24): the turn's progress for a reader, through a bounded buffer.

`EventRelay.handler` is the agent's Strands callback handler: Strands calls it on the turn's own thread for each
callback event and once with the result. It never waits: when the buffer is full the oldest event is dropped and
counted, since the run record and the audit are the durable copy. What it keeps is what a console shows: text deltas,
a tool's start (its name and ID, once), and the stop; never a tool's input or what it returned. `run_turn` closes the
relay when the turn ends, an error included, so a reader's loop ends.

Built in M06 with no reader: M07's API streams it (REQ-RUN-010), and `sdlc run --local` does not print it.
"""

import threading
from collections import deque
from collections.abc import Iterator
from typing import Any

SIZE = 1000  # events kept for a reader that falls behind


def _project(event: dict[str, Any], last_tool: str | None) -> dict[str, Any] | None:
    if isinstance(event.get("data"), str):
        return {"type": "text", "data": event["data"]}
    tool = event.get("current_tool_use")
    if isinstance(tool, dict) and tool.get("name") and tool.get("toolUseId") != last_tool:
        return {"type": "tool", "data": {"name": str(tool["name"]), "id": tool.get("toolUseId")}}
    if "result" in event:
        return {"type": "stop", "data": str(getattr(event["result"], "stop_reason", ""))}
    return None


class EventRelay:
    """One turn's events for one reader. Thread-safe: the turn writes on its thread, the reader reads on another."""

    def __init__(self, maxsize: int = SIZE) -> None:
        self._buffer: deque[dict[str, Any]] = deque()
        self._size = maxsize
        self._ready = threading.Condition()
        self._last_tool: str | None = None
        self.closed = False
        self.dropped = 0

    def __len__(self) -> int:
        with self._ready:
            return len(self._buffer)

    def handler(self, **event: Any) -> None:
        with self._ready:
            projected = None if self.closed else _project(event, self._last_tool)
            if projected is None:
                return
            if projected["type"] == "tool":
                self._last_tool = projected["data"]["id"]
            if len(self._buffer) >= self._size:
                self._buffer.popleft()
                self.dropped += 1
            self._buffer.append(projected)
            self._ready.notify_all()

    def close(self) -> None:
        with self._ready:
            self.closed = True
            self._ready.notify_all()

    def events(self) -> Iterator[dict[str, Any]]:
        """Each event as it comes, until the relay is closed and empty."""
        while True:
            with self._ready:
                self._ready.wait_for(lambda: self._buffer or self.closed)
                if not self._buffer:
                    return
                event = self._buffer.popleft()
            yield event

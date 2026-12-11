"""S-09: streaming events from the agent to SSE without blocking the loop.

The worker consumes ``agent.stream_async`` and puts each event on a bounded queue that the API's SSE
endpoint drains; a slow or absent reader must neither block the agent nor grow memory without bound
(the queue drops the oldest progress events and keeps a count, since the run record and audit are the
durable copy).

Pass (SDD §17): events reach the reader within 2 s of the model emitting them, and the event loop
stays responsive (a heartbeat keeps ticking) while the agent streams and while the reader stalls.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from m01.events import EventRelay
from m01.fake_model import ScriptedModel, Text


class Paced(ScriptedModel):
    """Emits each text chunk 0.3 s apart and stamps when it emitted it."""

    def __init__(self) -> None:
        super().__init__(lambda request: [Text("unused")])
        self.emitted: dict[str, float] = {}

    async def stream(self, *args: Any, **kwargs: Any):  # type: ignore[no-untyped-def,override]
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        for i in range(8):
            await asyncio.sleep(0.3)
            chunk = f"chunk-{i} "
            self.emitted[chunk] = time.monotonic()
            yield {"contentBlockDelta": {"delta": {"text": chunk}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {"metadata": {"usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2}, "metrics": {"latencyMs": 1}}}


async def heartbeat(ticks: list[float], stop: asyncio.Event) -> None:
    while not stop.is_set():
        ticks.append(time.monotonic())
        await asyncio.sleep(0.05)


def max_gap(ticks: list[float]) -> float:
    return max(b - a for a, b in zip(ticks, ticks[1:], strict=False))


async def test_events_reach_the_reader_within_two_seconds(workspace, build):
    model = Paced()
    agent, _ = build(lambda r: [], model=model, memory=False, session=False)
    relay = EventRelay(maxsize=100)
    received: dict[str, float] = {}
    ticks: list[float] = []
    stop = asyncio.Event()

    async def reader() -> None:
        async for event in relay.events():
            text = event.get("data")
            if isinstance(text, str):
                received[text] = time.monotonic()

    beat = asyncio.create_task(heartbeat(ticks, stop))
    read = asyncio.create_task(reader())
    await relay.pump(agent.stream_async("go"))
    stop.set()
    await asyncio.gather(beat, read)
    assert set(model.emitted) <= set(received)
    assert max(received[c] - model.emitted[c] for c in model.emitted) < 2.0
    assert max_gap(ticks) < 0.5


async def test_a_stalled_reader_neither_blocks_the_agent_nor_grows_memory(workspace, build):
    model = Paced()
    agent, _ = build(lambda r: [], model=model, memory=False, session=False)
    relay = EventRelay(maxsize=5)
    ticks: list[float] = []
    stop = asyncio.Event()
    beat = asyncio.create_task(heartbeat(ticks, stop))
    started = time.monotonic()
    await relay.pump(agent.stream_async("go"))  # nobody reads
    elapsed = time.monotonic() - started
    stop.set()
    await beat
    assert elapsed < 8 * 0.3 + 2.0
    assert relay.queue.qsize() <= 5 and relay.dropped > 0
    assert max_gap(ticks) < 0.5

"""The event relay (S-09; owner 2026-12-24): what the turn's callback handler keeps for a reader, and what it never
does. The two timing cases run a real turn in `test_builder.py`."""

import json
import threading
from types import SimpleNamespace
from typing import Any

from sdlc_runtime.events import EventRelay


def drain(relay: EventRelay, timeout: float = 2.0) -> list[dict[str, Any]]:
    """The reader's view after the turn: every buffered event, then the end; a relay never closed fails here."""
    out: list[dict[str, Any]] = []
    reader = threading.Thread(target=lambda: out.extend(relay.events()), daemon=True)
    reader.start()
    reader.join(timeout)
    assert not reader.is_alive(), "the relay was never closed"
    return out


def test_text_tool_starts_and_the_stop_are_relayed_never_a_tools_input_or_result() -> None:
    """S-09's projection: what the console shows. A tool's input and what it returned stay in the run's session and
    records, never on the relay; a tool's streamed input is one start, not one event per delta."""
    relay = EventRelay()
    relay.handler(data="writing ", delta={"text": "writing "})
    use = {"toolUseId": "tool-1", "name": "shell", "input": '{"command": "cat INPUT-7f3a'}
    relay.handler(type="tool_use_stream", delta={"toolUse": {"input": "x"}}, current_tool_use=use)
    relay.handler(type="tool_use_stream", delta={"toolUse": {"input": "y"}}, current_tool_use={**use, "input": "{}"})
    relay.handler(type="tool_stream", tool_stream_event={"tool_use": use, "data": "RESULT-91c2"})
    relay.handler(message={"role": "user", "content": [{"toolResult": {"content": [{"text": "RESULT-91c2"}]}}]})
    relay.handler(current_tool_use={"toolUseId": "tool-2", "name": "read_file", "input": {}})
    relay.handler(result=SimpleNamespace(stop_reason="end_turn", message={"content": "RESULT-91c2"}))
    relay.close()
    events = drain(relay)
    assert events == [
        {"type": "text", "data": "writing "},
        {"type": "tool", "data": {"name": "shell", "id": "tool-1"}},
        {"type": "tool", "data": {"name": "read_file", "id": "tool-2"}},
        {"type": "stop", "data": "end_turn"},
    ]
    assert "INPUT-7f3a" not in json.dumps(events) and "RESULT-91c2" not in json.dumps(events)


def test_a_full_relay_drops_its_oldest_event_and_counts_it() -> None:
    """S-09: the turn never waits for its reader; the run record and the audit are the durable copy."""
    relay = EventRelay(maxsize=2)
    for text in ("a", "b", "c"):
        relay.handler(data=text)
    assert len(relay) == 2 and relay.dropped == 1
    relay.close()
    assert [e["data"] for e in drain(relay)] == ["b", "c"]


def test_the_end_is_never_dropped_and_nothing_follows_it() -> None:
    """A full relay still ends; an event after the end (a background task's, say) is not relayed."""
    relay = EventRelay(maxsize=1)
    relay.handler(data="a")
    relay.close()
    relay.handler(data="late")
    relay.close()
    assert drain(relay) == [{"type": "text", "data": "a"}]


def test_a_waiting_reader_gets_an_event_from_the_turns_thread() -> None:
    relay = EventRelay()
    got: list[dict[str, Any]] = []
    reader = threading.Thread(target=lambda: got.extend(relay.events()), daemon=True)
    reader.start()

    def turn() -> None:
        relay.handler(data="x")
        relay.close()

    threading.Thread(target=turn).start()
    reader.join(2)
    assert not reader.is_alive() and got == [{"type": "text", "data": "x"}]

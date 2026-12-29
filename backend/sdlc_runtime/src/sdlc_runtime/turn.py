"""One turn of a node's agent, for the worker (SDD §6.1 steps 4-5): the seam where only `sdlc_runtime` touches Strands.

`run_turn` invokes the built agent once and reports its stop reason, how the policy plugin saw the turn end
(`Ended`), its final text, the agent's own tool calls in this turn and its delegates' (the eval graders', D-73), and
any error, for `outcome` to map to the run's and node's status. A plugin state that cannot be read
after the turn is an error (fail closed), never a finish.

The invocation runs on a daemon thread of its own and the caller waits for it, so Ctrl-C there (`KeyboardInterrupt`)
cancels the turn and waits for it to stop at its next safe point: the turn ends `cancelled` and the worker writes the
run's end (owner 2026-12-24: aborted, its node pending). A second Ctrl-C raises `Quit` at once, without waiting for a
turn a long tool holds; the worker cleans up and writes no end (owner 2026-12-24). `cancel` is the first stop, for
the worker's other threads.
"""

import contextvars
import threading
from dataclasses import dataclass
from typing import Any

from sdlc_core.evals import ToolCall

from sdlc_runtime.build import Built
from sdlc_runtime.plugin import Ended

WAIT = 0.1  # seconds between the caller's looks for a Ctrl-C


@dataclass(frozen=True)
class Turn:
    stop_reason: str | None
    ended: Ended
    error: BaseException | None
    interrupts: tuple[Any, ...] = ()  # the pending asks of a paused turn, as Strands gives them
    text: str = ""  # the final message's text blocks
    tool_calls: tuple[ToolCall, ...] = ()  # the agent's own calls in this turn, never a delegate's
    delegated: tuple[ToolCall, ...] = ()  # the calls of the delegates it made in this turn


def cancel(built: Built) -> None:
    """Stops the turn at its next safe point, background tasks included; it ends `cancelled`. Thread-safe."""
    built.agent.cancel(cancel_background_tasks=True)


class Quit(KeyboardInterrupt):
    """A second Ctrl-C: the caller quits without waiting for the turn to stop."""


def run_turn(built: Built, prompt: Any) -> Turn:
    """`prompt`: the node's task, a reopened run's note, or a paused run's interrupt responses."""
    done = threading.Event()
    box: dict[str, Any] = {}
    before, made = len(built.agent.messages), len(built.children)
    context = contextvars.copy_context()  # the caller's trace reaches each model call

    def invoke() -> None:
        try:
            box["result"] = context.run(built.agent, prompt)
        except Exception as error:
            box["error"] = error
        finally:
            if built.relay is not None:
                built.relay.close()  # the reader's loop ends with the turn, an error included
            done.set()

    threading.Thread(target=invoke, name="turn", daemon=True).start()
    cancelled = False
    while not done.is_set():
        try:
            done.wait(WAIT)  # in slices: a blocked wait never sees a pending Ctrl-C
        except KeyboardInterrupt:
            if cancelled:
                raise Quit from None
            cancelled = True
            cancel(built)  # wait on: the turn ends cancelled
    if "error" in box:
        return Turn(None, _ended(built), box["error"])
    try:
        ended = built.plugin.ended()
    except Exception as error:
        return Turn(None, _ended(built), error)
    result = box["result"]
    return Turn(
        str(result.stop_reason),
        ended,
        None,
        tuple(result.interrupts or ()),
        text=_text(result.message),
        tool_calls=_calls(built.agent.messages[before:]),
        delegated=tuple(call for child in built.children[made:] for call in _calls(child.messages)),
    )


def _text(message: Any) -> str:
    return "\n".join(b["text"] for b in (message or {}).get("content", []) if "text" in b).strip()


def _calls(messages: Any) -> tuple[ToolCall, ...]:
    return tuple(
        ToolCall(b["toolUse"]["name"], dict(b["toolUse"].get("input") or {}))
        for m in messages
        if m.get("role") == "assistant"
        for b in m.get("content", [])
        if "toolUse" in b
    )


def _ended(built: Built) -> Ended:
    try:
        return built.plugin.ended()
    except Exception:  # the error the turn raised is the one reported
        return Ended()

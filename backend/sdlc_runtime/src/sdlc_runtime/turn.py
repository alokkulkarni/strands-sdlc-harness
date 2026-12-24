"""One turn of a node's agent, for the worker (SDD §6.1 steps 4-5): the seam where only `sdlc_runtime` touches Strands.

`run_turn` invokes the built agent once and reports its stop reason, how the policy plugin saw the turn end
(`Ended`), and any error, for `outcome` to map to the run's and node's status. A plugin state that cannot be read
after the turn is an error (fail closed), never a finish.
"""

from dataclasses import dataclass
from typing import Any

from sdlc_runtime.build import Built
from sdlc_runtime.plugin import Ended


@dataclass(frozen=True)
class Turn:
    stop_reason: str | None
    ended: Ended
    error: BaseException | None
    interrupts: tuple[Any, ...] = ()  # the pending asks of a paused turn, as Strands gives them


def run_turn(built: Built, prompt: Any) -> Turn:
    """`prompt`: the node's task, a reopened run's note, or a paused run's interrupt responses."""
    try:
        result = built.agent(prompt)
        ended = built.plugin.ended()
    except Exception as error:
        return Turn(None, _ended(built), error)
    return Turn(str(result.stop_reason), ended, None, tuple(result.interrupts or ()))


def _ended(built: Built) -> Ended:
    try:
        return built.plugin.ended()
    except Exception:  # the error the turn raised is the one reported
        return Ended()

"""The run's heartbeat (owner 2026-12-24): it renews the lease every beat; a refusal (the claim is lost) cancels the
turn at once, and a transient error retries at the next beat unless the lease would end before it."""

from __future__ import annotations

import threading
import time

from sdlc_state.errors import RefusedError
from sdlc_worker.run import Heartbeat


def beating(renew: object, *, every: float, lease: float, run_for: float) -> list[float]:
    lost: list[float] = []
    start = time.monotonic()
    with Heartbeat(renew, every, lease, lambda: lost.append(time.monotonic() - start)):  # type: ignore[arg-type]
        time.sleep(run_for)
    return lost


def test_a_refused_renewal_cancels_the_turn_at_once() -> None:
    calls: list[int] = []

    def refused() -> None:
        calls.append(1)
        raise RefusedError("N01-clarify is not running under run-1")

    assert len(beating(refused, every=0.02, lease=10.0, run_for=0.2)) == 1
    assert calls == [1]  # no renewal after the claim is lost


def test_a_transient_error_retries_at_the_next_beat_and_the_turn_goes_on() -> None:
    calls: list[int] = []

    def flaky() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise OSError("git push: the remote hung up")

    assert beating(flaky, every=0.02, lease=10.0, run_for=0.2) == []
    assert len(calls) >= 3


def test_transient_errors_cancel_the_turn_once_the_lease_would_end_before_the_next_try() -> None:
    def down() -> None:
        raise OSError("git push: the remote hung up")

    lost = beating(down, every=0.05, lease=0.2, run_for=0.5)
    assert len(lost) == 1 and 0.1 <= lost[0] < 0.3  # the try after the last one would come past the lease's end


def test_a_renewal_moves_the_leases_end() -> None:
    calls: list[int] = []
    gate = threading.Event()

    def renew() -> None:
        calls.append(1)
        if gate.is_set():
            raise OSError("down")

    def later() -> None:
        time.sleep(0.3)
        gate.set()

    threading.Thread(target=later).start()
    # renewed for 0.3 s against a 0.2 s lease, then down: it is lost about 0.2 s after the last renewal, not at 0.2 s
    lost = beating(renew, every=0.05, lease=0.2, run_for=0.8)
    assert len(lost) == 1 and lost[0] > 0.35

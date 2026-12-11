"""S-19, offline: restoring the per-request call id (``m01.gateway._reset``).

A stream finalised from another context (an event loop shutting down its async generators) cannot reset the context
variable; that must not raise over the real error. In the same context the id is restored.
"""

from __future__ import annotations

import contextvars

from m01 import gateway


def test_reset_restores_the_call_id_in_the_same_context() -> None:
    def run() -> str | None:
        token = gateway._CALL.set("call-1")
        assert gateway._CALL.get() == "call-1"
        gateway._reset(token)
        return gateway._CALL.get()

    assert contextvars.copy_context().run(run) is None


def test_reset_from_another_context_does_not_raise() -> None:
    def make() -> contextvars.Token[str | None]:
        return gateway._CALL.set("call-1")

    token = contextvars.copy_context().run(make)
    with_raw_reset = contextvars.copy_context()
    try:
        with_raw_reset.run(gateway._CALL.reset, token)
    except ValueError:
        pass
    else:  # pragma: no cover - the control: a raw reset from another context must raise, or this test proves nothing
        raise AssertionError("a raw reset from another context did not raise")
    contextvars.copy_context().run(gateway._reset, token)  # the guard: no exception

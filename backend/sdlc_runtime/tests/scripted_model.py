"""A scripted Strands model for the runtime's offline tests (ported from spikes/m01/fake_model.py).

Each call to `stream` is recorded (system prompt, messages, tool names) and answered by the next turn of a script:
a list of text and tool-call blocks. When the script runs out it answers "done". No network, no cost.
"""

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from strands.models import Model


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class ToolCall:
    name: str
    input: dict[str, Any]
    id: str = field(default_factory=lambda: f"tool-{uuid.uuid4().hex[:8]}")


Block = Text | ToolCall


@dataclass
class Request:
    """One recorded model request."""

    system_prompt: str | None
    messages: list[dict[str, Any]]
    tool_names: list[str]

    def tool_results(self) -> list[dict[str, Any]]:
        """The tool results in the last user message."""
        last = self.messages[-1] if self.messages else {}
        return [block["toolResult"] for block in last.get("content", []) if "toolResult" in block]

    def last_text(self) -> str:
        last = self.messages[-1] if self.messages else {}
        return "\n".join(block.get("text", "") for block in last.get("content", []))


class ScriptedModel(Model):
    """A `strands.models.Model` whose answers come from a script of turns."""

    def __init__(self, *turns: Sequence[Block], model_id: str = "harness/test-fake") -> None:
        self.turns = [list(turn) for turn in turns]
        self.config: dict[str, Any] = {"model_id": model_id}
        self.requests: list[Request] = []

    def update_config(self, **model_config: Any) -> None:
        self.config.update(model_config)

    def get_config(self) -> Any:
        return self.config

    async def structured_output(  # type: ignore[override]
        self, output_model: type[Any], prompt: Any, system_prompt: str | None = None, **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        raise NotImplementedError  # the runtime's tests never ask for structured output
        yield {}

    async def stream(  # type: ignore[override]
        self,
        messages: Any,
        tool_specs: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        names = [spec["name"] for spec in (tool_specs or [])]
        self.requests.append(Request(system_prompt, json.loads(json.dumps(messages, default=str)), names))
        blocks = self.turns.pop(0) if self.turns else [Text("done")]
        yield {"messageStart": {"role": "assistant"}}
        for block in blocks:
            if isinstance(block, Text):
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": block.text}}}
            else:
                yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": block.id, "name": block.name}}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(block.input)}}}}
            yield {"contentBlockStop": {}}
        stop = "tool_use" if any(isinstance(b, ToolCall) for b in blocks) else "end_turn"
        yield {"messageStop": {"stopReason": stop}}
        yield {
            "metadata": {"usage": {"inputTokens": 3, "outputTokens": 2, "totalTokens": 5}, "metrics": {"latencyMs": 1}}
        }

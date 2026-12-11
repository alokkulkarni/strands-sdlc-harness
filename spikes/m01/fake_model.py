"""A scripted Strands model for offline spike tests.

It stands in for "the model" and for "the model's next request at the gateway": each call to
``stream`` is recorded (system prompt, messages, tool names) and answered by a responder the test
supplies. No network, no cost. Anything a real provider would add (native web search, caching) is
out of scope; those questions are marked ``gateway`` and run against LiteLLM instead.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from strands.models import Model


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Call:
    name: str
    input: dict[str, Any]
    id: str = field(default_factory=lambda: f"tool-{uuid.uuid4().hex[:8]}")


Block = Text | Call


@dataclass
class Request:
    """One recorded model request."""

    system_prompt: str | None
    messages: list[dict[str, Any]]
    tool_names: list[str]

    def text(self) -> str:
        """Every text the request carries (system prompt, text blocks, tool results), joined."""
        parts = [self.system_prompt or ""]
        for message in self.messages:
            for block in message.get("content", []):
                if "text" in block:
                    parts.append(block["text"])
                if "toolResult" in block:
                    for item in block["toolResult"].get("content", []):
                        if "text" in item:
                            parts.append(item["text"])
                        if "json" in item:
                            parts.append(json.dumps(item["json"]))
        return "\n".join(parts)

    def tool_results(self) -> list[dict[str, Any]]:
        """The tool results in the last user message."""
        if not self.messages:
            return []
        last = self.messages[-1]
        return [block["toolResult"] for block in last.get("content", []) if "toolResult" in block]


Responder = Callable[[Request], Sequence[Block]]


def script(*turns: Sequence[Block], facts: Sequence[str] = ()) -> Responder:
    """A responder that answers the agent's own calls in order, then ends with text.

    A memory extractor's request gets ``facts`` (once) as the JSON array the extractor parses, then
    an empty array, which it reads as "no facts".
    """
    queue = list(turns)
    pending_facts = [list(facts)]

    def respond(request: Request) -> Sequence[Block]:
        if _is_auxiliary(request):
            batch = pending_facts.pop() if pending_facts else []
            return [Text(json.dumps([{"content": fact} for fact in batch]))]
        if queue:
            return queue.pop(0)
        return [Text("done")]

    return respond


def routed(parent: Sequence[Sequence[Block]], child: Sequence[Sequence[Block]], marker: str = "CHILD-TASK") -> Responder:
    """A responder for a parent and one delegate: requests whose first user message holds ``marker``
    are the delegate's; each side answers from its own queue, then ends with text."""
    queues = {"parent": list(parent), "child": list(child)}

    def respond(request: Request) -> Sequence[Block]:
        if _is_auxiliary(request):
            return [Text("[]")]
        side = "child" if marker in first_user_text(request) else "parent"
        if queues[side]:
            return queues[side].pop(0)
        return [Text(f"{side} done")]

    return respond


def first_user_text(request: Request) -> str:
    for message in request.messages:
        if message.get("role") == "user":
            return "\n".join(b.get("text", "") for b in message.get("content", []))
    return ""


def _is_auxiliary(request: Request) -> bool:
    """A memory extractor's request (its system prompt asks for durable facts)."""
    return "extract durable facts" in (request.system_prompt or "").lower()


class ScriptedModel(Model):
    """A ``strands.models.Model`` whose answers come from a responder."""

    def __init__(self, responder: Responder, *, model_id: str = "harness/spike-fake") -> None:
        self.responder = responder
        self.config: dict[str, Any] = {"model_id": model_id}
        self.requests: list[Request] = []

    def update_config(self, **model_config: Any) -> None:
        self.config.update(model_config)

    def get_config(self) -> Any:
        return self.config

    async def structured_output(  # type: ignore[override]
        self, output_model: type[Any], prompt: Any, system_prompt: str | None = None, **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        request = Request(system_prompt, list(prompt), [])
        self.requests.append(request)
        blocks = self.responder(request)
        payload = next((b.input for b in blocks if isinstance(b, Call)), {})
        yield {"output": output_model(**payload)}

    async def stream(  # type: ignore[override]
        self,
        messages: Any,
        tool_specs: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        names = [spec["name"] for spec in (tool_specs or [])]
        system = system_prompt
        if system is None and kwargs.get("system_prompt_content"):
            system = "\n".join(b.get("text", "") for b in kwargs["system_prompt_content"])
        request = Request(system, json.loads(json.dumps(messages, default=str)), names)
        self.requests.append(request)
        blocks = list(self.responder(request))
        yield {"messageStart": {"role": "assistant"}}
        for block in blocks:
            if isinstance(block, Text):
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": block.text}}}
                yield {"contentBlockStop": {}}
            else:
                yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": block.id, "name": block.name}}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(block.input)}}}}
                yield {"contentBlockStop": {}}
        stop = "tool_use" if any(isinstance(b, Call) for b in blocks) else "end_turn"
        yield {"messageStop": {"stopReason": stop}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }

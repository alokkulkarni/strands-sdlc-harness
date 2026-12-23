"""The smart profile's classifier, behind a Strands-free interface (SDD §9.4, REQ-POL-010, D-24).

The plugin asks it about a call that passed steps 1 to 3 and needs a decision: it sees only the structured call,
never the agent's conversation, and answers whether a person must decide. The real one, through the gateway with
the model alias `harness/policy-classifier`, is M12's; tests use a fake. Its error, timeout or a verdict that is not
one denies.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ClassifierRequest:
    """What the classifier sees: the call (tool and typed arguments), the rule that raised it, agent and profile."""

    tool: str
    arguments: Mapping[str, object]
    rule: str
    agent: str
    profile: str


@dataclass(frozen=True)
class Verdict:
    flagged: bool  # a person must decide
    reason: str


class Classifier(Protocol):
    model: str  # the model alias it answers with, for the record

    async def classify(self, request: ClassifierRequest) -> Verdict: ...

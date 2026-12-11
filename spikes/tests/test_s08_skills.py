"""S-08: skills from many folders, metadata only up front.

Findings that shaped this test: the ``AgentSkills`` plugin reads filesystem skill sources through the
agent's sandbox, so skills kept by the worker (``definitions/``, at the run's pinned commit) would have
to be mounted into every run container. ``Skill`` instances resolve without the sandbox, so the worker
parses each ``SKILL.md`` itself and passes instances built with ``Skill.from_content`` (which also keeps a
worker path out of the prompt's ``<location>``). Skill text is reviewed harness content, so the policy
plugin does not wrap the ``skills`` tool's result as untrusted data.

Pass (SDD §17): the agent loads the right skill on demand: the first request lists every skill's name
and description from both folders and none of their bodies; after the agent activates one skill, the
next request carries that skill's body, unwrapped, and no other skill's body.
"""

from __future__ import annotations

from pathlib import Path

from strands.vended_plugins.skills import AgentSkills, Skill

from m01.fake_model import Call, script
from m01.policy import Decision, SpikePolicy

from .test_s17_result_envelope import outside_envelope


def write_skill(root: Path, name: str, description: str, body: str) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    path = folder / "SKILL.md"
    path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n")
    return path


def worker_skills(tmp_path: Path) -> list[Skill]:
    core, team = tmp_path / "definitions" / "skills" / "sdlc-core", tmp_path / "definitions" / "skills" / "team-x"
    paths = [
        write_skill(core, "write-adr", "Write an architecture decision record", "BODY-ADR-1: use the ADR template"),
        write_skill(core, "review-diff", "Review a diff against the rubric", "BODY-REVIEW-2: check every REQ"),
        write_skill(team, "deploy-notes", "Team X deploy notes", "BODY-DEPLOY-3: blue-green only"),
    ]
    return [Skill.from_content(p.read_text()) for p in paths]


def test_metadata_up_front_and_the_body_on_demand(workspace, tmp_path, build):
    policy = SpikePolicy(run_id="run-k", decide=lambda n, a: Decision(True, "allowed"), trusted_results={"skills"})
    turns = [[Call("skills", {"skill_name": "review-diff"})]]
    agent, model = build(script(*turns), plugins=[policy], skills=AgentSkills(skills=worker_skills(tmp_path)))
    agent("review the change")
    first, after = model.requests[0], model.requests[1]
    for name in ("write-adr", "review-diff", "deploy-notes"):
        assert name in (first.system_prompt or "")
    assert "BODY-" not in first.text()
    assert "<location>" not in (first.system_prompt or "")  # no worker path in the prompt
    assert "BODY-REVIEW-2" in after.text()
    assert "BODY-REVIEW-2" in outside_envelope(after.text())  # trusted: not wrapped as data
    assert "BODY-ADR-1" not in after.text() and "BODY-DEPLOY-3" not in after.text()

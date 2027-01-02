"""The `sdlc` command (D-50, D-51; SDD §5): `init`, `plan status|validate|md|reopen|abandon`, `gate verify|record` and
`audit verify`, each a thin wrapper over the `sdlc_state` function of the same name; `run --node <id> --local`
(SDD §6.4), the worker in-process (`sdlc_worker.local`, imported only by that command), configured from the
environment (`.env.example`), whose exit code is 0 only when the run succeeded; and `evals run [suite]` (carried
REQ-QA-003, D-73), the eval cases on the eval host (`sdlc_worker.evals`), configured as local mode is, whose exit code
is 1 when a case failed or regressed and 2 when the cost cap stopped it (`--json`'s `partial` tells that from invalid
usage).

Ported from sdlc-harness `21adf8c` `packages/cli/src/cli.ts` (`run`, `out`, `fail` and these commands' actions),
`bin.ts` and `index.ts`. `run` returns the exit code: 0 ok, 1 refused (a rule, a failed gate or check, git), 2 invalid
usage or input. Global options, before or after the command: `--cwd <dir>` (the repository to work in) and `--json`
(one JSON object: `ok`, the command's fields, and on an error `error` and `code`). The command writes nothing itself:
what it writes, `sdlc_state` writes (D-39). GitHub is the person's own `gh` login (D-50).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, NoReturn, Protocol

from sdlc_core.gates import VERIFY_NAMES
from sdlc_state.audit import audit_verify
from sdlc_state.branching import branched_node
from sdlc_state.catalogue import Catalogue, load_catalogue
from sdlc_state.checkout import GitError, repo_root
from sdlc_state.checks_drift import Drift, verify_drift
from sdlc_state.conformance import person_only
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_binding import JIRA
from sdlc_state.gate_record import RecordOptions, gate_record
from sdlc_state.gate_verify import gate_verify, pending_gate_notes
from sdlc_state.github import GitHub
from sdlc_state.init import InitOptions, RepoReads, init, parse_approvers
from sdlc_state.plan_abandon import abandon
from sdlc_state.plan_dag import active_plan, plan_status, plan_validate
from sdlc_state.plan_md import plan_md
from sdlc_state.plan_reopen import reopen
from sdlc_state.repo_files import NotRegularError, read_regular

OK, REFUSED, INVALID = 0, 1, 2
# the largest verdict file `gate record --file` reads (upstream's VERDICT_FILE_MAX)
VERDICT_FILE_MAX = 1024 * 1024
EXECUTORS = ("claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host")


class Hub(GitHub, RepoReads, Protocol):
    """GitHub as the command reaches it: the state library's reads and init's."""


@dataclass(frozen=True)
class LocalSeams:
    """What `sdlc run --local` is given in place of the environment, the Docker daemon, the gateway's models and the
    harness checkout's bundle (a test's); None takes the real one."""

    env: Mapping[str, str] | None = None
    docker: Any = None
    models: Any = None
    bundle: Any = None


@dataclass(frozen=True)
class EvalSeams:
    """What `sdlc evals run` is given in place of the environment, the gateway's models (a fake run's), the run
    containers, the checkout's `evals/` and `.build-logs/evals/`, and its bundle (a test's); None takes the real one."""

    env: Mapping[str, str] | None = None
    models: Any = None
    workspaces: Any = None
    root: Path | None = None
    logs: Path | None = None
    bundle: Any = None


class _ExitError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class _Parser(argparse.ArgumentParser):
    """argparse that prints through the command's output and raises instead of exiting."""

    out: Callable[[str], None] = print

    def _print_message(self, message: str, file: Any = None) -> None:
        if message:
            type(self).out(message.rstrip())

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            type(self).out(message.rstrip())
        raise _ExitError(OK if status == 0 else INVALID)

    def error(self, message: str) -> NoReturn:
        raise UsageError(f"{message} (see {self.prog} --help)")


def _definitions() -> Path:
    """`definitions/` of the checkout this command runs from (the uv workspace, SDD §5)."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "definitions" / "agents").is_dir() and (parent / "definitions" / "profiles").is_dir():
            return parent / "definitions"
    raise UsageError("definitions/ not found: run sdlc from the strands-sdlc-harness checkout (uv run sdlc)")


def _parser(out: Callable[[str], None]) -> _Parser:
    parser_class: type[_Parser] = type("Parser", (_Parser,), {"out": staticmethod(out)})
    common = parser_class(add_help=False)
    common.add_argument("--cwd", default=argparse.SUPPRESS, help="repository to work in (default: here)")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    p = parser_class(prog="sdlc", description="State, plans and gates of a change (D-51).", parents=[common])
    cmds = p.add_subparsers(
        dest="command", required=True, metavar="{init,plan,gate,audit,run,evals}", parser_class=parser_class
    )

    def sub(group: Any, name: str, help_: str, **kw: Any) -> Any:
        return group.add_parser(name, help=help_, description=help_, parents=[common], **kw)

    def with_change(c: Any) -> Any:
        c.add_argument("--change", help="change ID (default: from the current branch)")
        return c

    i = sub(cmds, "init", "onboard this repository (idempotent); the enforcement mode from branch protection (D-49)")
    i.add_argument("--profile", help="lite, smart or regulated (default lite)")
    i.add_argument("--approver", action="append", default=[], metavar="@user", help="every human gate's approver")
    i.add_argument(
        "--approvers", type=parse_approvers, metavar="PAIRS", help="per gate: specFreeze=@a+@b,prodRelease=@c"
    )
    i.add_argument("--integration-branch", help="integration branch (default develop)")

    plan = sub(cmds, "plan", "the plan of the active change")
    pc = plan.add_subparsers(dest="plan", required=True, metavar="{status,validate,md,reopen,abandon}")
    with_change(sub(pc, "status", "nodes and their status"))
    with_change(sub(pc, "validate", "check the plan against the plan rules"))
    md = with_change(sub(pc, "md", "write plan.md and plan/<node-id>.md per build node (keeps a coder's text)"))
    md.add_argument("--agent", help="with --run-id: checked against the hooks' record of the calling run")
    md.add_argument("--run-id", help="with --agent: the run the hooks recorded calling this command")
    md.add_argument("--author", action="append", default=[], metavar="@login", help="a person who authored it")
    ro = with_change(sub(pc, "reopen", "reopen a node (a person's form needs --reason)"))
    ro.add_argument("node")
    ro.add_argument("--reason", help="why, in one line (at most 200 characters)")
    form = ro.add_mutually_exclusive_group()
    form.add_argument("--conflict", action="store_true", help="three-level: on a -r<k> branch whose PR conflicts")
    form.add_argument("--refreeze", action="store_true", help="three-level: the spec node's re-freeze draft run")
    ro.add_argument("--run-id", help="three-level: the run that takes the node (default: generated)")
    ro.add_argument("--executor", choices=EXECUTORS, help="three-level: executor")
    ro.add_argument("--lease", type=_minutes, metavar="MINUTES", help="three-level: how long the lease lasts")
    ab = with_change(sub(pc, "abandon", "abandon the change: its index entry and plan (carried SH-02 §6)"))
    ab.add_argument("--reason", required=True, help="why, in one line")

    gate = sub(cmds, "gate", "record and verify gate verdicts")
    gc = gate.add_subparsers(dest="gate_command", required=True, metavar="{verify,record}")
    gv = with_change(sub(gc, "verify", "check spec integrity, verdicts, sessions and attestations"))
    gv.add_argument("--gate", help="only this gate (or chain: only the upstream check)")
    gv.add_argument("--skip-gate", metavar="GATE", help="leave out evidence-complete (its own required check in CI)")
    gv.add_argument("--node", help="three-level change: the node PR's verify at its node branch's head")
    gv.add_argument("--phase", help="three-level change: the phase PR's verify at its phase branch's head")
    gr = with_change(sub(gc, "record", "record a verdict (JSON on stdin, or --file) for a node's gate"))
    gr.add_argument("--node", required=True, help="node ID")
    gr.add_argument("--gate", required=True, help="gate ID")
    gr.add_argument("--human", action="store_true", help="a person's approval (needs --ref or --pr)")
    gr.add_argument("--ref", help="URL of the GitHub review or approval")
    gr.add_argument("--pr", help="with --human: read the approval from this pull request's reviews")
    gr.add_argument("--file", help="read the verdict from this file in the checkout instead of stdin")

    audit = sub(cmds, "audit", "the local audit log")
    ac = audit.add_subparsers(dest="audit_command", required=True, metavar="{verify}")
    av = sub(ac, "verify", "check the hash chain of every run's audit records")
    av.add_argument("--dir", help="check the chains below this folder instead: a worker's run volume's audit/")

    r = with_change(sub(cmds, "run", "run a plan node's agent: local mode only until the API runs nodes (SDD §6.4)"))
    r.add_argument("--node", required=True, help="node ID; a paused node resumes under its run")
    r.add_argument("--local", action="store_true", help="in this process, on a local bare origin, with the test key")
    r.add_argument("--prompt", help="what the run is asked (default: the node, its description, inputs and outputs)")

    ev = sub(cmds, "evals", "the agents' eval cases (carried REQ-QA-003)")
    ec = ev.add_subparsers(dest="evals_command", required=True, metavar="{run}")
    er = sub(ec, "run", "run eval cases on the eval host under a cost cap: exit 1 a case failed, 2 the cap stopped it")
    er.add_argument("suite", nargs="?", help="one suite, a folder of evals/ (default: every suite)")
    er.add_argument("--case", action="append", default=[], metavar="NAME", help="only this case (repeatable)")
    er.add_argument("--runs", type=_runs, help="runs of each case (default: at least 3, REQ-QA-003)")
    er.add_argument(
        "--max-cost-usd", default="5", metavar="USD", help="the cap of the whole run, at most 10 (default 5)"
    )
    er.add_argument(
        "--pin", action="append", default=[], metavar="[ALIAS=]PIN", help="every alias, or one, on a gateway pin"
    )
    return p


def _runs(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"--runs takes a whole number of at least 1, not {value}")
    return int(value)


def _minutes(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError(f"--lease takes whole minutes, not {value}")
    return int(value)


def _verdict_file(root: Path, cwd: Path, path: str) -> str:
    """The verdict JSON of `path`, a regular file of at most 1 MiB inside the checkout (upstream's `verdictFile`)."""
    given = cwd / path
    if not given.exists():
        raise UsageError(f"{path} not found")
    real, top = given.resolve(), root.resolve()
    if real != top and top not in real.parents:
        raise UsageError(
            f"{path} is outside the checkout: --file reads a verdict from a file in it (or pipe it on stdin)"
        )
    try:
        data = read_regular(real, VERDICT_FILE_MAX)
    except NotRegularError:
        raise UsageError(f"{path} is not a regular file") from None
    if data is None:
        raise UsageError(f"{path} is {real.stat().st_size} bytes; a verdict file is at most {VERDICT_FILE_MAX}")
    return data.decode("utf-8", errors="replace")


class _Command:
    def __init__(
        self,
        args: argparse.Namespace,
        out: Callable[[str], None],
        github: Hub | None,
        stdin: Callable[[], str] | None,
        local: LocalSeams | None = None,
        evals: EvalSeams | None = None,
    ) -> None:
        self.args = args
        self.local = local or LocalSeams()
        self.evals = evals or EvalSeams()
        self.json = bool(getattr(args, "json", False))
        self.cwd = Path(getattr(args, "cwd", None) or os.getcwd()).resolve()
        self.write = out
        self._github = github
        self.stdin = stdin or sys.stdin.read
        self._catalogue: Catalogue | None = None

    @property
    def github(self) -> Hub:
        if self._github is None:
            from sdlc_cli.gh import GhGitHub

            self._github = GhGitHub()
        return self._github

    @property
    def catalogue(self) -> Catalogue:
        if self._catalogue is None:
            self._catalogue = load_catalogue(_definitions())
        return self._catalogue

    def root(self) -> Path:
        return repo_root(self.cwd)

    def out(self, data: dict[str, Any], lines: Sequence[str]) -> int:
        if self.json:
            self.write(json.dumps({"ok": True, **data}, indent=2))
        else:
            for line in lines:
                self.write(line)
        return OK

    def failed(self, data: dict[str, Any], lines: Sequence[str]) -> int:
        """A check that failed: its own lines, exit 1, and no other message."""
        if self.json:
            self.write(json.dumps({"ok": False, "code": REFUSED, **data}, indent=2))
        else:
            for line in lines:
                self.write(line)
        return REFUSED

    # --- init ---------------------------------------------------------------------------------------------------------

    def init(self) -> int:
        a = self.args
        r = init(
            self.root(),
            InitOptions(a.profile, a.approver, a.approvers, a.integration_branch),
            catalogue=self.catalogue,
            github=self.github,
        )
        data = {
            "written": r.written,
            "unchanged": r.unchanged,
            "kept": r.kept,
            "warnings": r.warnings,
            "integrationBranch": {"name": r.integration_branch.name, "created": r.integration_branch.created},
            "stateBranch": {"name": r.state_branch.name, "created": r.state_branch.created},
            "enforcement": r.enforcement,
            **({"github": r.github} if r.github else {}),
        }
        integration = r.integration_branch.name
        created = "created from main" if r.integration_branch.created else "exists"
        return self.out(
            data,
            [
                *(f"wrote {f}" for f in r.written),
                *(f"kept {f} (differs from what init writes; not overwritten)" for f in r.kept),
                *(f"warning: {w}" for w in r.warnings),
                f"enforcement: {r.enforcement} ({r.enforcement_why})",
                f"integration branch {integration}: {created}",
                f"state branch {r.state_branch.name}: {'created' if r.state_branch.created else 'exists'}",
                "next:",
                f"  - commit the written files to {integration} through a reviewed PR",
            ],
        )

    # --- plan ---------------------------------------------------------------------------------------------------------

    def plan_status(self) -> int:
        root = self.root()
        s = plan_status(root, self.args.change)
        nodes = {n["id"]: n for n in active_plan(root, self.args.change).plan["nodes"]}
        lines = [f"{s.change_id} on {s.branch}  (spec {'frozen' if s.spec_freeze else 'not frozen'})"]
        if s.abandonment:
            b = s.abandonment
            lines.append(f"abandoned by {b.get('by')} ({b.get('at')}): {b.get('reason')}")
        for n in s.nodes:
            was = nodes.get(n["id"], {})
            who = was.get("agent") or f"human: {', '.join(was.get('approvers') or [])}"
            label = ""
            if n.get("reopened"):
                then = (
                    "its approvers approve it again"
                    if was.get("kind") == "human-gate"
                    else "claim it and record its gates again"
                )
                why = n.get("reopenedBecause")
                label = (
                    f"  (reopened after the re-freeze: {then})"
                    if why == "the re-freeze"
                    else f"  (reopened: {why}: {then})"
                )
            if n.get("leaseExpired"):
                claim = was.get("claim") or {}
                label += (
                    f"  (lease of {claim.get('runId')} expired at {claim.get('leaseUntil')}; a claim takes it over)"
                )
            lines.append(f"{n['id']:<22} {n['phase']:<3} {n['status']:<15} {who}{label}")
        for w in s.waiting:
            what = w.get("node") or (f"phase {w['phase']}" if w["level"] == "phase" else "the change")
            lines.append(
                f"waiting for a person: {w['level']} PR #{w['pr']} ({what}, {w['branch']}): gh pr review {w['pr']} "
                "--approve; then merge_request merges it"
            )
        data = {
            "changeId": s.change_id,
            "branch": s.branch,
            "status": s.status,
            "specFreeze": s.spec_freeze,
            "counts": s.counts,
            "nodes": s.nodes,
            **({"abandonment": s.abandonment} if s.abandonment else {}),
            **({"waiting": s.waiting} if s.waiting else {}),
        }
        return self.out(data, lines)

    def plan_validate(self) -> int:
        r = plan_validate(self.root(), catalogue=self.catalogue, change=self.args.change)
        if not r.ok:
            return self.failed(
                {"issues": [asdict(i) for i in r.issues]}, [f"{i.rule} {i.path}  {i.message}" for i in r.issues]
            )
        return self.out({"changeId": r.change_id, "issues": []}, [f"{r.change_id}: plan valid ({r.nodes} nodes)"])

    def plan_md(self) -> int:
        a = self.args
        r = plan_md(
            self.root(), catalogue=self.catalogue, change=a.change, agent=a.agent, run_id=a.run_id, author=a.author
        )
        return self.out(
            asdict(r),
            [
                f"wrote {r.index}",
                *(f"wrote {f}" for f in r.written),
                *(f"kept {f} (a coder's text)" for f in r.kept),
                *(f"removed {f} (no longer a build node)" for f in r.removed),
            ],
        )

    def plan_reopen(self) -> int:
        a = self.args
        root = self.root()
        plan = active_plan(root, a.change).plan
        node = next((n for n in plan["nodes"] if n.get("id") == a.node), None)
        # a three-level change's writer node goes back to its branches (the orchestrator's form); any other reopen is
        # a person's, in their own terminal (upstream's personOnly)
        if node is None or not branched_node(plan, node):
            if not (a.conflict or a.refreeze):
                person_only("reopening a node")
        r = reopen(
            root,
            a.node,
            a.reason,
            catalogue=self.catalogue,
            change=a.change,
            conflict=a.conflict,
            refreeze=a.refreeze,
            run_id=a.run_id,
            executor=a.executor,
            lease_minutes=a.lease,
        )
        n = r.node
        data = {
            "node": n["id"],
            "status": n["status"],
            **({"branch": n.get("branch"), "claim": n.get("claim")} if r.run_id else {}),
            "reason": r.reason,
            "superseded": r.superseded,
            "dependants": r.dependants,
        }
        superseded = [f"  superseded verdict: {p}" for p in r.superseded]
        stays = [
            f"  {d} depends on it and stays complete: reopen it too if it reviewed or used {n['id']}'s earlier work"
            for d in r.dependants
        ]
        if r.run_id:
            return self.out(
                data,
                [
                    f"{n['id']} reopened on {n.get('branch')} ({r.run_id}); {n['status']}, attempts kept "
                    f"({n.get('attempts', 0)}){f'; reason: {r.reason}' if r.reason else ''}",
                    *superseded,
                    *([] if a.refreeze else stays),
                    f"next: its run takes {n['id']} on its branch; its gates are reviewed again",
                ],
            )
        return self.out(
            data,
            [
                f"{n['id']} reopened: pending, attempts kept ({n.get('attempts', 0)}); reason: {r.reason}",
                *superseded,
                *stays,
                f"next: {n['id']} is claimed again, fixed, then its reviews again",
            ],
        )

    def plan_abandon(self) -> int:
        a = self.args
        r = abandon(self.root(), a.reason, github=self.github, catalogue=self.catalogue, change=a.change)
        return self.out(
            {
                "changeId": r.change_id,
                "by": r.by,
                "reason": r.reason,
                "at": r.at,
                "entryWritten": r.entry_written,
                "planWritten": r.plan_written,
                "left": r.left,
            },
            [
                f"{r.change_id} abandoned by {r.by} ({r.at}): {r.reason}",
                *(["still yours to end (keep any work you want first):"] if r.left else []),
                *(f"  - {x}" for x in r.left),
            ],
        )

    # --- gate and audit -----------------------------------------------------------------------------------------------

    def gate_verify(self) -> int:
        a = self.args
        if a.gate is not None and a.gate not in VERIFY_NAMES:
            raise UsageError(
                f"--gate {a.gate} is no gate: one of {', '.join(VERIFY_NAMES)} "
                "(or leave --gate out to check every gate)"
            )
        if a.skip_gate is not None and a.skip_gate != "evidence-complete":
            raise UsageError(
                f"--skip-gate takes only evidence-complete (its own required check in CI), not {a.skip_gate}"
            )
        if a.skip_gate is not None and a.gate is not None:
            raise UsageError("--skip-gate and --gate do not go together")
        level = a.node is not None or a.phase is not None
        if level and a.gate is not None:
            raise UsageError("--node and --phase verify one level whole: no --gate")
        root = self.root()
        failures = gate_verify(
            root,
            a.change,
            catalogue=self.catalogue,
            github=self.github,
            gate=a.gate,
            skip=[a.skip_gate] if a.skip_gate else [],
            node=a.node,
            phase=a.phase,
        )
        # carried D-54: a change's whole verify also compares the config with what GitHub enforces (lite: warnings)
        drift = Drift([], [], []) if a.gate or level else verify_drift(root, self.github, catalogue=self.catalogue)
        failures = [*failures, *drift.failures]
        told = {
            **({"warnings": drift.warnings} if drift.warnings else {}),
            **({"notes": drift.notes} if drift.notes else {}),
        }
        warned = [f"warning: {w}" for w in drift.warnings]
        if failures:
            return self.failed({"failures": failures, **told}, [*(f"✗ {f}" for f in failures), *warned])
        if not (a.gate or level):
            return self.out({"failures": [], **told}, [*warned, "gate verify: ok"])
        # carried DEV-283: a gate a node still needs a verdict for is said on the ok line, never a bare ok
        notes = pending_gate_notes(root, a.change, a.gate, catalogue=self.catalogue) if a.gate else []
        shown = f" ({'; '.join(notes) if notes else a.gate})" if a.gate else ""
        if level:
            shown = f" (node {a.node})" if a.node is not None else f" (phase {a.phase})"
        return self.out({"failures": [], **({"notes": notes} if notes else {})}, [f"gate verify: ok{shown}"])

    def gate_record(self) -> int:
        a = self.args
        jira = a.human and a.ref is not None and JIRA.fullmatch(a.ref.strip()) is not None
        if a.file is not None and (a.pr is not None or jira):
            raise UsageError(
                "--file gives the verdict JSON, not with --pr or a Jira --ref (they read the approval itself)"
            )
        pr: int | None = None
        if a.pr is not None:
            if not a.pr.isdigit() or a.pr.startswith("0"):
                raise UsageError("--pr takes a pull request number")
            pr = int(a.pr)
        root = self.root()
        if a.file is not None:
            text = _verdict_file(root, self.cwd, a.file)
        elif pr is None and not jira:
            text = self.stdin()
        else:
            text = ""  # --pr and a Jira reference read the approval itself: nothing on stdin
        r = gate_record(
            root,
            a.change,
            RecordOptions(a.node, a.gate, text, human=a.human, ref=a.ref, pr=pr),
            catalogue=self.catalogue,
            github=self.github,
        )
        v = r.verdict
        return self.out(
            {"path": r.path, "verdict": v["verdict"], **({"note": r.note} if r.note else {})},
            [
                f"recorded {v['gate']} = {v['verdict']} on {v['node']} ({r.path})",
                *([f"note: {r.note}"] if r.note else []),
            ],
        )

    def audit_verify(self) -> int:
        folder = getattr(self.args, "dir", None)
        r = audit_verify(self.root(), folder=Path(self.cwd, folder)) if folder else audit_verify(self.root())
        if r.failures:
            return self.failed(
                {"files": r.files, "records": r.records, "failures": r.failures}, [f"✗ {f}" for f in r.failures]
            )
        return self.out(
            {"files": r.files, "records": r.records}, [f"audit verify: ok ({r.records} records in {r.files} files)"]
        )

    # --- run ----------------------------------------------------------------------------------------------------------

    def run_node(self) -> int:
        a = self.args
        if not a.local:
            raise UsageError("sdlc run needs --local: until the API runs nodes, a node runs only in local mode (§6.4)")
        from sdlc_runtime import telemetry
        from sdlc_worker.local import LocalConfig, run_local  # the worker only for this command

        seams = self.local
        environ = os.environ if seams.env is None else seams.env
        telemetry.install(environ)  # SDD §14: the SDK tracer provider, before the run's first span
        ran = run_local(
            self.root(),
            a.node,
            harness=_definitions().parent,
            config=LocalConfig.from_env(environ),
            catalogue=self.catalogue,
            change=a.change,
            prompt=a.prompt,
            docker=seams.docker,
            models=seams.models,
            bundle=seams.bundle,
        )
        o = ran.outcome
        data = {
            "node": a.node,
            "runId": ran.run_id,
            "run": o.run,
            "nodeStatus": o.node,
            "pausedReason": o.paused_reason,
            "reason": o.reason,
            "problem": ran.problem,
            "kept": None if ran.kept is None else str(ran.kept),
            "unrevoked": ran.unrevoked,
        }
        lines = [f"{a.node}: run {o.run}; node {o.node} ({ran.run_id})"]
        lines += [f"  {why}" for why in (o.paused_reason, o.reason, ran.problem) if why]
        if ran.kept is not None:  # critic M1: the run's commits are there, not on origin
            lines.append(f"  kept its workspace at {ran.kept}: it has commits origin lacks")
        if ran.unrevoked is not None:  # security review of 9982374: never reported as a clean end
            lines.append(f"  its gateway key was not revoked ({ran.unrevoked}): it ends at its expiry")
        if o.run == "succeeded" and ran.problem is None and ran.unrevoked is None:
            return self.out(data, lines)
        return self.failed(data, lines)

    # --- evals -------------------------------------------------------------------------------------------------------

    def evals_run(self) -> int:
        a = self.args
        from sdlc_runtime import telemetry
        from sdlc_worker.evals import evals_run, parse_cap  # the worker only for this command

        seams = self.evals
        environ = os.environ if seams.env is None else seams.env
        cap = parse_cap(a.max_cost_usd)
        telemetry.install(environ)
        ran = evals_run(
            _definitions().parent,
            env=environ,
            suite=a.suite,
            names=a.case,
            runs=a.runs,
            cap=cap,
            pin=a.pin,
            models=seams.models,
            workspaces=seams.workspaces,
            root=seams.root,
            logs=seams.logs,
            bundle=seams.bundle,
        )
        report = ran.report
        cases = [
            {
                "name": r.name,
                "status": r.status,
                "passes": r.passes,
                "runs": len(r.runs),
                "meanScore": r.mean_score,
                "model": report.models.get(r.name, ""),
                "reasons": list(r.reasons),
                "errors": [run.error for run in r.runs if run.error],
            }
            for r in report.results
        ]
        data = {
            "cases": cases,
            "spentUsd": report.spent_usd,
            "cap": cap,
            "partial": report.partial,
            "anthropicOnly": ran.pins.anthropic_only,
            "results": str(ran.results),
        }
        lines = []
        for r in report.results:
            lines.append(f"{r.name}: {r.status} ({r.passes} of {len(r.runs)} runs, mean score {r.mean_score:.2f})")
            lines += [f"  {why}" for why in [*r.reasons, *(run.error for run in r.runs if run.error)]]
        stopped = "; stopped at the cap: the result is partial" if report.partial else ""
        lines.append(f"spent ${report.spent_usd:.4f} of ${cap:g}{stopped}")
        if ran.pins.anthropic_only:
            lines.append("every model call was pinned to the Anthropic API")
        lines.append(f"results: {ran.results}")
        code = report.exit_code
        if self.json:
            self.write(json.dumps({"ok": code == OK, "code": code, **data}, indent=2))
        else:
            for line in lines:
                self.write(line)
        return code


def run(
    argv: Sequence[str],
    *,
    out: Callable[[str], None] | None = None,
    github: Hub | None = None,
    stdin: Callable[[], str] | None = None,
    local: LocalSeams | None = None,
    evals: EvalSeams | None = None,
) -> int:
    """Runs `sdlc` with `argv` (no program name) and returns its exit code. `github` defaults to the person's `gh`,
    `local` to the environment, the Docker daemon and the gateway."""
    write = out or print
    as_json = "--json" in argv

    def fail(message: str, code: int, data: dict[str, Any] | None = None) -> int:
        if as_json:
            write(json.dumps({"ok": False, "error": message, "code": code, **(data or {})}, indent=2))
        else:
            write(message)
        return code

    try:
        args = _parser(write).parse_args(list(argv))
        cmd = _Command(args, write, github, stdin, local, evals)
        action: Callable[[], int] = {
            "init": cmd.init,
            "plan": lambda: getattr(cmd, f"plan_{args.plan}")(),
            "gate": lambda: getattr(cmd, f"gate_{args.gate_command}")(),
            "audit": lambda: getattr(cmd, f"audit_{args.audit_command}")(),
            "run": cmd.run_node,
            "evals": lambda: getattr(cmd, f"evals_{args.evals_command}")(),
        }[args.command]
        return action()
    except _ExitError as done:
        return done.code
    except RefusedError as err:
        return fail(f"refused: {err}", REFUSED, err.details)
    except GitError as err:
        return fail(f"error: {err}", REFUSED)
    except Exception as err:  # UsageError and anything unexpected: invalid input, no stack trace
        return fail(f"error: {err}", INVALID)


def main() -> None:  # pragma: no cover - the console script; `run` is what the tests call
    sys.exit(run(sys.argv[1:]))

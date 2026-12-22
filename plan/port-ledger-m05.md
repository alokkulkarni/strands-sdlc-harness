# M05 port ledger

What M05 (`sdlc_policy`) ports from sdlc-harness `21adf8c` `packages/hooks-runtime` (587 cases in 66 test files) and
where, and what each PR leaves open (CLAUDE.md rule 11). Ours are under `backend/sdlc_policy/`.

M05 PRs, in order (owner 2026-12-22): **5a** the Cedar compiler and golden bundle, the shell splitter and the engine
core; **5b** the stateful rules of SDD §9.3 with their parity table; **5c** stop rules, interrupts, step 4 by profile
with a fake classifier, the untrusted-data envelope, and the Strands plugin in `sdlc_runtime`.

Of the upstream cases, about 275 test rule logic and carry over as tool-call cases (5b); about 210 test shell-string
forms, which port as deny cases of the splitter or Cedar (5b); about 100 test Claude Code and Copilot payloads and
hosts, which do not port (SDD §9.3: those operations are typed tools now, ADR-0006).

## PR 5a

No upstream case is ported in 5a: it is new code against SDD §9.1, §9.2 and §9.5, with its own tests
(`test_compile.py`, `test_shell.py`, `test_paths.py`, `test_engine.py`). The bundle is pinned by golden files in
`backend/sdlc_policy/tests/data/golden/`; regenerate with `uv run python -m sdlc_policy.compile
backend/sdlc_policy/tests/data/golden`.

Owner decisions (2026-12-22), where the spec is silent:

- **Grep and Glob** (SDD §6.2 "run as read-only shell commands", no command named): every agent is granted `grep`,
  `find` and `ls`; find's `-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`, `-fprint`, `-fprint0`, `-fprintf` and
  `-fls` are forbidden; no `rg` (its `--pre` runs a program).
- **`retrieve_context` and `search_memory`**, Strands defaults that §9.2's default list does not name, are granted.
- **Time budget** (REQ-POL-006 names none): 50 ms for steps 1–3, an engine parameter.
- **MCP environments** are checked by 5b's `mcp-allowlist`, not Cedar: no `environment` context key, no re-freeze.
- **Read-only shell writes** (from the security review): a read-only agent's shell line that writes a file (`>`,
  `>>`, `--output`) is denied by the engine before Cedar, rule `read-only-shell-write`.

Read from the spec without a question: a writer's `git ` becomes the typed `commit` and `push` and the reads SDD §6
names (`git status`, `diff`, `log`, `show`); the bundle is a library compile, a committed golden and a drift test,
with no new `sdlc` command (ADR-0008); the shell splitter is in 5a, because without it `git log && git push` would
be decided on its first command.

Found and handled:

- cedarpy 4.12.2 returns `Allow` with an error in its diagnostics when a forbid reads a missing context key or the
  principal has no entity. The engine allows only when there is no error, and always passes the schema, which
  refuses a request missing a context key (`test_a_context_key_the_engine_does_not_fill_denies`).
- The compiler reuses `sdlc_core`'s agent and `mcp-access` validation, so its errors read as theirs.
- From the commit security reviews: a shell forbid matches when each of its words appears anywhere in the command,
  so neither a granted wrapper (`xvfb-run git push`) nor git's global options (`git -C . push`) carry a forbidden
  command past it (it may deny a command that only mentions the words, such as `git log --grep push`); every suffix
  of a short-option word is a path (`-rf/etc/passwd`); `>&1x` is refused (bash writes a file `1x`); every prefix of
  `--output` is a write (git takes abbreviated long options); an unprintable character other than tab and newline,
  and an unquoted `~` after `=` or `:`, make a line unreadable; a trailing `;` is refused.
- From the validator: a decision record keeps no reason text, which quotes the call (SDD §9.5, carried SH-10
  §9.4); the deny's reason goes to the agent only. An allow's record names the sorted grants behind it
  (REQ-POL-007).

Open, for 5b or the owner:

- **Arguments Cedar cannot narrow.** Cedar reads no arguments (M01 S-07), so a typed-tool entry narrower than its
  command is granted the whole tool; the manifest's `report` lists each one. Among them: security-reviewer's
  `harness delivery verify --build-only` (`delivery_verify`), the orchestrator's and mcp-engineer's
  `harness evidence attach --kind …` (`evidence_attach`), and `harness re rules candidates|validate|review|confirm`
  (`rules_register`). 5b, or each typed tool's input schema in M06, narrows them; the gate-ownership rule for
  `record_gate` and `record_verdict` (REQ-POL-003, `gates.produces`) is 5b.
- **Typed tools no carried command grants**: `await_nodes` and `ask_clarifications` (SDD §7, orchestrator). They
  have no `bashAllow` source; M06 places them, or the owner grants them.
- `harness mcp` (mcp-engineer) maps to `mcp_*` registry tools that do not exist yet (carried REQ-MCP-006).
- Scanner report flags (semgrep, trivy, syft and gitleaks options that name an output file) are not among the
  read-only shell writes; the read-only worktree mount (SDD §6.2) stops them.
- **General-purpose runtimes** granted by the carried definitions (`node`, `npx`, `xvfb-run`, `dotnet`, build tools)
  can run anything their arguments say (`node -e "…"`); Cedar grants the program, not what it runs. The sandbox
  (no credentials, read-only git directory, the egress proxy) is the control there, as in sdlc-harness.
- `destination` is filled for `web_fetch` but no policy reads it: no governance file lists per-agent destinations,
  and the egress proxy enforces the web route (SDD §9.6).
- **REQ-POL-002's per-agent writable paths and network destinations** have no source in `definitions/` or
  `governance/`; 5a compiles the worktree, credential and `.git` path forbids only. The owner rules on both before
  M05 closes.
- The time budget is measured after the decision returns: an allow over 50 ms denies, but a hung rule is not
  interrupted. 5b's rules that read git or plan state need a bound of their own.

Left for M06 (REQ-POL-001, -007, REQ-QA-002, REQ-AGT-003): the hash chain and `sdlc audit verify`, the bundle hash
in the run record, and a golden file for each built agent configuration. 5c adds the Strands plugin and its
enumeration of built tools (REQ-POL-001).

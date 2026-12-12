---
name: citation-check
description: How the validator checks the citations in reverse-engineered output — the sample, fetching the cited source with harness re cite, what counts as support, and the citations gate. Use as the validator on brownfield and as-is nodes.
---

# Citation check

Reverse-engineered documents (as-is docs, rules, dependency maps, UI inventory) cite the source they come
from as `path/to/file.ext:L120-L148` (SDD 05 §9). The validator checks that the citations hold, against
the revision the node analysed (the commit its run record names, or the branch head when it names none).

## Sample

`harness re citations --node <id>` draws the sample from the node's outputs with a seed derived from the
node and HEAD (nobody picks it; `--seed` is for the harness's own tests): every citation behind a number (a
rule's condition), at least one per document, then `reverseEngineering.citationSamplePercent` percent of the
base branch's `.harness/config.yaml` (default 20; `--percent` may raise it, never lower it). It fetches each and
fails mechanically the ones that cannot be fetched, a rule whose number is not in its cited lines, and a
dependency span that is not a node or edge of the graph. It writes the report to
`.harness/changes/<id>/evidence/citations/<node>.json` (agents never edit it); `plan complete` commits it and
`gate verify` draws the sample again on the PR, from the node and the verified HEAD. It states the graph's gaps when the graph is incomplete: say so in your verdict.

Then judge the sampled citations it passed: does each support its claim (below)? Add citations behind a
security claim to what you read.

## Fetch the source

- `harness re cite <citation>` prints the exact cited lines (refused outside the repository and for secrets);
  the `code-intel` MCP server's `cite` tool does the same once granted.
- A citation you cannot fetch fails: a missing file, or a line range outside the file.

## Support

A citation supports its claim when the cited lines, read on their own, show what the claim says: the same
condition, value, branch or call. Not support: a neighbouring function, a comment that disagrees with the
code, a test that only mentions the behaviour, or a claim that needs code outside the cited range.

## Verdict

- Any sampled citation that does not support its claim fails the `citations` gate; list every failure
  with the citation, the claim and what the source shows.
- Record on each node that carries the gate: `harness gate record --node <id> --gate citations` (JSON on
  stdin, `reviewer.kind: agent`, `authors` = the agent sessions of that node's run records, or left out: the CLI takes them from the hooks' records).
- Report the numbers: citations in the node, sampled, failed.

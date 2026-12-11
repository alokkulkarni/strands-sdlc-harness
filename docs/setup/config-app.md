# Config App: setup checklist

The config App opens configuration PRs on this repository for the console's editors (SDD §11.3, REQ-CON-007…009).
The owner creates it by hand (D-38). Nothing uses it until M09, and its private key is generated and stored in the
secret store in M07, not before.

## Create the App

On GitHub: **Settings → Developer settings → GitHub Apps → New GitHub App**.

| Field | Value |
|---|---|
| Name | `strands-sdlc-harness-config` (or any free name; its bot login becomes `<name>[bot]`) |
| Homepage URL | this repository's URL |
| Webhook | **Active: off** (the API calls GitHub; GitHub never calls the App) |
| Repository permissions | **Contents: Read and write** · **Pull requests: Read and write** · Metadata: Read (set by GitHub) |
| Every other permission | No access. Without **Workflows** the App cannot change `.github/workflows/`, so it cannot rewrite the `proposer-not-approver` gate; no Administration or Actions access either |
| Subscribe to events | none |
| Where can this App be installed | **Only on this account** |

## Install it

**Install App → Only select repositories → `strands-sdlc-harness`**. Not on any other repository (D-38).

## Do not do yet

- Do not generate a private key. M07 generates it and puts it straight into the secret store (D-38); it never goes in
  this repository, a `.env` file or a run's sandbox (CLAUDE.md rules 18, 20).

## Record

App ID and installation ID are not secrets. Note them in the M07 PR that stores the key.

## Why the PRs it opens still need a person

The App's PRs change `definitions/` or `governance/` and carry a `Proposed-by` trailer, so `proposer-not-approver`
refuses them until someone who is not a proposer approves the head commit (D-37). A PR the App opens without a trailer
is refused outright.

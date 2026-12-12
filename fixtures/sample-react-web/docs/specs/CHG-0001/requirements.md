# CHG-0001 — Account nicknames (seeded feature request)

Fixture feature for the sdlc-harness stack agents (M09). Frozen in the fixture: web-qa writes the failing tests
from these acceptance criteria; the React engineer makes them pass. The API side is `REQ-ACC-010` in
`sample-java-service`; this app calls it.

## REQ-ACC-011 Show and edit an account nickname (web)

- **AC-1** The account page shows the account's nickname under the owner's name, or the text `No nickname` when
  the API returns `"nickname": null`.
- **AC-2** The page has a form with a text input labelled `Nickname` and a button `Save nickname`. Submitting
  sends `PUT /api/accounts/{id}/nickname` with `{"nickname": <input>}`; on `200` the page shows the returned
  nickname and announces `Nickname saved` in a status region.
- **AC-3** On a `400` response the page keeps the input value, shows the error text
  `Nickname must be 1 to 30 characters` tied to the input (`aria-describedby`), and marks the input
  `aria-invalid="true"`.
- **AC-4** The account page, with the form, has no WCAG 2.2 AA violations (axe), and the form works by keyboard
  alone (NFR-009).

## Out of scope

Removing a nickname; editing anything else on the account.

# CHG-0001 — Account nicknames (seeded feature request)

Fixture feature for the sdlc-harness stack agents (M09). Frozen in the fixture: QA agents write the failing
tests from these acceptance criteria; the Java engineer makes them pass.

## REQ-ACC-010 Set an account nickname (API)

An account holder can give an account a nickname so they can tell their accounts apart.

- **AC-1** `PUT /api/accounts/{id}/nickname` with body `{"nickname": "Holiday fund"}` returns `200` and the
  account JSON with `"nickname": "Holiday fund"`; a following `GET /api/accounts/{id}` returns the same nickname.
- **AC-2** The nickname is trimmed before it is stored. A nickname that is blank after trimming, or longer than
  30 characters, is rejected with `400` and an `application/problem+json` body whose `errors` member names the
  field `nickname`; the stored nickname does not change.
- **AC-3** `PUT /api/accounts/{id}/nickname` for an account that does not exist returns `404` as
  `application/problem+json`.
- **AC-4** `GET /api/accounts/{id}` for an account without a nickname returns `"nickname": null`.

## Out of scope

Removing a nickname; nickname uniqueness; authentication (the fixture has none).

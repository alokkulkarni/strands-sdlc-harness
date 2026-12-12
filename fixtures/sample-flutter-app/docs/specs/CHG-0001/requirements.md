# CHG-0001 — Account nicknames (seeded feature request, mobile)

Fixture feature for the sdlc-harness mobile agents (M09). mobile-qa writes the failing widget tests from these
acceptance criteria; the Flutter engineer makes them pass.

## REQ-ACC-012 Show and edit an account nickname (Flutter)

- **AC-1** The account screen shows the account's nickname under the owner's name, or `No nickname` when it has
  none (`Account.nickname` is `null`).
- **AC-2** The screen has a text field labelled `Nickname` and a button `Save nickname`; saving calls
  `AccountRepository.setNickname(id, nickname)` and shows the returned nickname and a `Nickname saved` snack bar.
- **AC-3** A nickname that is blank after trimming or longer than 30 characters is not sent: the field shows
  `Nickname must be 1 to 30 characters`.
- **AC-4** The field and button have semantics labels and tap targets of at least 48×48 dp (WCAG 2.2 AA,
  NFR-009).

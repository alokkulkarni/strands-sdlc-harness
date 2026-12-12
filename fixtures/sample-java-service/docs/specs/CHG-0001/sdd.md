# CHG-0001 — Design

- `account` gains a nullable column `nickname VARCHAR(30)` (`schema.sql`).
- `Account` gains a `nickname` component (nullable `String`).
- `AccountController` gains `PUT /api/accounts/{id}/nickname` taking `{"nickname": string}`; validation with
  Jakarta Bean Validation on a request record; errors as RFC 9457 problem details (`errors`: list of
  `{field, message}`).
- `AccountRepository` gains `updateNickname(id, nickname)` returning whether a row changed.

## Contract

```yaml
PUT /api/accounts/{id}/nickname:
  requestBody: { nickname: string (1..30 after trim) }
  responses:
    200: Account { id, owner, balance, currency, nickname }
    400: ProblemDetail { title, status, errors: [{ field, message }] }
    404: ProblemDetail
```

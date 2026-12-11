# CHG-0001 — Design (web)

- `api.ts`: `Account` gains `nickname: string | null`; new `setNickname(id, nickname)` calling
  `PUT /api/accounts/{id}/nickname` and throwing `ApiError` with the status on a non-2xx response.
- `AccountPage.tsx`: shows the nickname (or `No nickname`) and a `NicknameForm` (new component,
  `src/NicknameForm.tsx`): labelled input, submit button, status region for success, error text tied to the
  input with `aria-describedby` and `aria-invalid`.
- States: loading, error (existing), loaded; saving disables the button.
- Styling with the existing CSS custom properties only; contrast at least 4.5:1.

## Contract (from sample-java-service)

```yaml
PUT /api/accounts/{id}/nickname:
  requestBody: { nickname: string (1..30 after trim) }
  responses:
    200: Account { id, owner, balance, currency, nickname }
    400: ProblemDetail { title, status, errors: [{ field, message }] }
    404: ProblemDetail
```

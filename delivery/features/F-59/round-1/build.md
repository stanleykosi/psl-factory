STATUS: READY
COMMIT: c84d92377626709c35ecb21f6c39138327656b16
BUILDER: builder
LANE: full

## What works
- `/accounts/recovery/`: asks for a work email, sends `POST /accounts/recovery/request` (session read first, one csrf retry), then shows "Check your email." with the same text for every address. "Use a different email" returns to the form. Board text with "works for 30 minutes".
- `/accounts/recovery/link/`: reads the token from the fragment into memory, clears the address bar, reads the session, posts the token only in the JSON body, reads the session again, then shows "Choose a new password" (hint "At least 12 characters"). No token (reload) asks `GET /accounts/recovery/password`. Wrong, expired, used and consumed links all show one "This link can't be used" state with "Send me a new link". Server messages for a refused password show under the right field; fields are cleared after every attempt. Done is plain text with a Sign in link to `/sign-in`; no auto sign-in, no /me call.
- Sign-in page: "Forgot your password?" is now a link (href `/accounts/recovery`; Next strips the trailing slash).
- Both new paths are public (no bars, no /me). Link page metadata sets referrer no-referrer.
- Mock: `mock/recovery.mjs`, four routes in the live shapes, binding in the `psl_mock_recovery` cookie; fixture token `mock-recovery-good`.
- Figures 30 and 12 live only in `src/features/sign-in/password-policy.ts`; no length check anywhere.
- Shared pieces (`BrandColumn`, `NewPasswordFields`) already existed on main from F-60; reused unchanged. `NewPasswordFields` fields are named `new-password` and `confirm-password` (display only; the API names are set in the request body).

## Held / not done
- Live checks (criteria 20 to 28) against local Django not run (brief says optional). Criterion 28 (emailed link host) stays a deployment check.
- Fidelity run not done (the brief forbids it); the new-password, unusable and done states have no board.
- `/accounts/recovery/link` bare path was not served-checked against the slash form by hand; the e2e hit both `link/` and the redirect forms.
- Spec says the sign-in link href is `/accounts/recovery/`; Next renders it without the trailing slash, both paths serve.

## Tests run (in frontend/)
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- New: `tests/recovery.test.tsx`, `tests/mock-recovery.test.ts` (contract shapes, csrf 403, scenarios 429/503/500). Changed: `tests/sign-in.test.tsx`, `e2e/sign-in.spec.ts` (link instead of plain sentence).
- Playwright (system Chrome, own config, ports 4850/4851), `e2e/recovery.spec.ts`: 8 passed at 1440 and 390 with axe clean in ask, field-error, sent, form, field-error from server, done, unusable states. (sign-in.spec also passed in the first run.)
- Whole `npx vitest run`: 241 files, 5405 tests, all passed. No old guard needed narrowing.

## Shared-code notes
- The mock's signed-out gate in `mock/server.mjs` (the `psl_mock_session=out` 401 line) now also skips `RECOVERY_PATHS`; one added condition.

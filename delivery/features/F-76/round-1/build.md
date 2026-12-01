STATUS: READY
COMMIT: 4521596334492f43c4a0a2d6bd45d437780f1e2e
BUILDER: builder
LANE: full

## What works
- `/setup/staff`: live list from `GET /api/v1/staff` (search, All/Active/Inactive, "<n> people" as served, ACTIVE / DEACTIVATED <date>, Last signed in / Never signed in, "Invited, not set up" group with Invite sent N days ago and expiry by status, independent Show more for people and invitations, not-available notice with "As of", empty, 401/403/404/error states, failed Show more keeps rows with retry).
- `/setup/staff/[personId]`: person header and "Access by workspace" (access, primary role or "No primary role set", the two "you can" lines only when true), paging, not-open state for 403/404 and for a non-numeric id with no request.
- No write control anywhere; only GETs are sent (tests assert it).
- Mock `mock/staff.mjs` + `mock/fixtures/staff/` (31 people, 26 invitations, person 12 with 21 workspaces), scenarios 401/403/404/422/503, empty, unavailable, unavailable-empty, later403; pm and none get 403.

## Held
- Invite, deactivate, restore, resend, edit roles (D-ADMIN-AUTHORITY open; spec out of scope).

## Differences from spec
- Dates in Africa/Lagos like the rest of Setup (not browser zone, A-9).
- `RulesReadState` does not exist; a small `StaffReadState` uses `NotOpenState` for 403/404.
- Show more is a plain button per group (server page size fixed at 25).
- Invited rows are cards on desktop too. Mock invitations follow `q` only.
- No Django run; live API not checked. No fidelity/checks.sh per brief.
- No change to `src/api`, `src/shell`, `src/features/workspace`.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- tests/mock-live-staff.test.ts (7), tests/staff-accounts.test.tsx (20), tests/next-config.test.ts: pass.
- Playwright via system Chrome, 1440 and 390, `next dev` 4810 + mock 4811: 8/8 (incl. axe, no side scroll).
- Whole `npx vitest run`: 235 files, 5257 tests pass. No old guard needed narrowing.

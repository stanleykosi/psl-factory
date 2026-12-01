STATUS: READY
COMMIT: abe785364b7f7c97aedd3d34d6407416e7bbe1e2
BUILDER: builder
LANE: full

## What works
BU totals (`finance-bu/v1`, panel key `business-units`, read from backend `STATION_PANELS`) is a live line adapter in `frontend/src/features/finance/business-units/` (model.ts, businessUnitsAdapter.ts, BusinessUnitActions.tsx), registered by one import line in `workspace/lines/index.ts`.
- The part drawn is a pure function of the served read: source review, investigating, held, result review, "Sent" note, reduced recipient view, plain.
- Inputs list with Needs you / Approved (kind and version match against `review_subjects`; reference words from the intake read, which is skipped for recipients and whose failure only drops the words).
- Held: headline, served `finding` as the single "Blocks publishing" reason (none when empty). Result: totals table from the served map (key = business unit, value = staff cost, formatted with served currency, null reads Unknown), no total row or percentage.
- Decide block: evidence radio from `proofs[]` (never preselected), Approve / Return (+ Withdraw approval in result review) per served purpose, off with the reason written until evidence is chosen. One `POST /reviews` per press via `useWorkCommand`; "Recorded: Approved/Returned/Withdrawn" only after the re-read no longer lists the purpose.
- 403 and 404 on the BU read give the same "This record is unavailable." `prepare_rule` and `restart` are descriptors only; no publish anywhere.
- Real contract note: `totals` is `{business unit: amount}` (backend `payload['by_bu']`), so no staff count exists and the Staff column is never drawn. Real review body matches the spec (checked in `apps/core/factory_api/reviews.py`).
- Mock: `frontend/mock/work-bu.mjs` (ids 7601-7610, not the spec's 4701), registered in `mock/server.mjs` and the allow-list. No `mock/finance*` change.

## Held (not built, and why)
- "Open Finance rules" link on held: the page cannot tell whether the person can reach `/setup/rules/finance`, so nothing is drawn (spec: otherwise nothing).
- `instruction_key` is not in `makeCommand`'s key-field list (shared, lane C); restart sets it through `fixed`.
- Live check against Django (acceptance 12, three sessions): not done; mock only.
- Fidelity tool not run (brief). Screens were not compared visually by me beyond Playwright layout/axe checks at both widths.

## Hidden under D-182/D-187
Staff and unit counts, group names and sizes, minimum size, owner names and FROM column, station track, "Ask Chidi", start time, the "Matches" verdict, note box, Start button.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- Whole `npx vitest run`: 218 files, 4955 tests passed (includes `tests/business-units-model.test.ts`, 14 tests, `next-config`, `mock-contract`, `line-adapter`).
- `e2e/finance-bu.spec.ts` through system Chrome on 4810/4811: 32/32 passed (16 at 1440, 16 at 390, with axe, no side scroll, canary disclosure, one-POST, stale, dropped answer, 422, intake failure, recipient). Temporary config deleted. No servers of mine remain on 4810/4811/8051.

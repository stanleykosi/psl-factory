STATUS: READY
COMMIT: 40fe17fd31290d188d528e58b400ef5a39c754b2
BUILDER: builder
LANE: full

## Acceptance I built to
1. /verified asks `queue=verified&page=1&limit=10` and draws columns OUTPUT, STATIONS, OWNER, PROOF, VERIFIED; the work reference sits under the title with the line title ("Finance ledger · INV-0398"); no reference is drawn when the row has none (`verified.test.tsx`).
2. Verified: STATIONS draws the row's station bar and words ("All 5 stations done"); a row with no station draws nothing. VERIFIED shows the tag and `verified_at`; a null `verified_at` reads "Unknown", never `updated_at`.
3. Verified: PROOF "Open output" opens the row's own `queue_output_url` (http/https only, new tab, noopener) with no extra read; a null or non-web url shows "No output file is attached. Open the item for its records." and no button.
4. Verified: the filter has a month choice (this month plus five earlier, Lagos time from `as_of`) that sends `verified_month=YYYY-MM` from page 1 and shows a removable "Verified" chip; Line still works.
5. /exceptions asks `queue=exceptions&page=1&limit=10`; each row shows the state tag with "Since {exception_started_at}" or, when the server has none, "Last updated {updated_at}"; reference and line title under the title; "What's being done" is `exception_next_step`, else `status_label`; station words under it when served; "Unassigned" for a null owner.
6. Exceptions: the filter has a State choice (all 11 live states) that sends `state=` from page 1 with a removable "State" chip.
7. Counts are honest on both: the server total only when `total_coverage` is complete ("6 OF 28 VERIFIED", "4 OPEN"); otherwise "{loaded}+" while more pages exist, never 0 for unknown; the footer reads "{n} showing" / "{n} of {total} showing". Coverage lines (as of, incomplete, still being checked) stay.
8. Rows per page 10 / 20 / 50 (default 10) sends `limit=` and restarts from page 1; "Show more" and "Keep looking" still work; a failed Show more keeps the rows.
9. 401 / 403 / 5xx / empty states unchanged; neither page writes (GET only).
10. No board part is invented: where a field is not served the part is absent or says Unknown.

## Summary
- Switches back on what D-182 hid in F-62, using the 1.24 to 1.27 list fields: reference, station, `verified_at`, `queue_output_url`, `exception_next_step`, `exception_started_at`, `total` with `total_coverage`, `limit`, `state`, `verified_month`.
- Verified outputs now follows the SCR-14 board: Output (kind and reference), Stations (the board's "Facts earned" bars drawn from the station), Proof, Verified; Owner kept; month filter and "6 OF 28" count back.
- All exceptions follows SCR-10: Since time, next step, kind and reference, a state filter, "N OPEN".
- Shared adapter `work-list` gains `verifiedMonth`, `ListFilter` (line, state, month), `listPaging`, `WorkListNotes`, `countText`, `recentMonths`; the old `LineFilter` and `WorkListFooter` (button without rows per page) are replaced. F-63's My work uses none of these (checked: tests green).

## Changes
- `frontend/src/features/work-list/`: `types.ts`, `useWorkList.ts` (verified_month), `coverage.ts` (countText, recentMonths), `WorkListParts.tsx` (ListFilter, listPaging, WorkListNotes), `RowStations.tsx` (new, imported by path because it reads My work's station words), `index.ts`.
- `frontend/src/features/verified/VerifiedList.tsx`, `verified.css`; `frontend/src/features/exceptions/ExceptionsList.tsx`, `exceptions.css`.
- `frontend/mock/live-work.mjs`: shared verified/exceptions rows carry the new fields; `verified_month` filter (400 off the verified queue or malformed); complete total only when a verified list fits one page.
- Tests: `verified`, `exceptions`, `work-list`, `exceptions-mock` rewritten or extended; `e2e/exceptions.spec.ts` rewritten (empty and closed lists answered at the request because the shell closes for persona none).

## Fixes
None (new follow-up feature; no earlier findings open).

## Acceptance criteria
1. [x] Verified columns and reference: `verified.test.tsx`; 1440 and 390 Playwright screenshots.
2. [x] Station and verified time / Unknown: test (second row) and screenshot.
3. [x] Proof: two Open output tests (direct, no `/work/{id}` read; javascript: refused).
4. [x] Month filter: test sends `verified_month=2026-11` from page 1; Playwright picks October 2026 and sees "6 VERIFIED" (mock total complete).
5. [x] Exceptions row: test and Playwright (Since and Station texts; "Last updated" fallback visible in the screenshot for rows without a start).
6. [x] State filter: test sends `state=effect_uncertain`.
7. [x] Counts: `work-list.test.ts` countText cases, page tests ("2 OF 28 VERIFIED", "2+ VERIFIED", "1+ OPEN").
8. [x] Rows per page: tests send `limit=20`, Playwright pages 10 then 20 rows with limit=10 requests.
9. [x] Errors and GET only: existing tests plus Playwright 403 and empty.
10. [x] Axe (wcag2a to 22aa) clean on both pages at both widths; no horizontal scroll.

## Validation
- `npx tsc --noEmit` clean; `npx eslint . --max-warnings 0` clean.
- Playwright (system Chrome, temp config in /private/tmp/claude-501/pw-f123/, production build, ports 4810 and 4811): 6 of 6 pass at 1440 and 390 (`e2e/exceptions.spec.ts`). Dev mode doubles the first request (strict mode), so the run used `next build` and `next start`.
- Whole `npx vitest run`: 248 of 249 files, 5647 of 5648 tests; the one failure, `delivery-release-live.test.tsx` (a request check), passes alone with the related files (76 tests) under machine load (load average about 180). That file is not touched.
- Not run (per brief): fidelity tool, `checks.sh`, live Django.

## Held, and where the spec or board differs
- Proof sentence ("Email delivery receipt · 03 Nov 11:20"): the list serves only `queue_output_url`, not a sentence, so PROOF is the Open output button. Needs a backend field if the board's sentence is wanted.
- Board's "Facts earned" is drawn as the station bar and headed STATIONS, because the list serves stations, not facts. Design engineer to confirm the heading.
- `queue_output_url` is an API path (for example `/api/v1/work/412/report`), so the button opens that read in a new tab, as the old Open output did with `output_url`. A readable page for an output is not served.
- `total` is null whenever the list spans more than one page except for mine/active (backend rule), so Verified and Exceptions show "N+" for most real lists. This is honest, not a bug.
- Exception `exception_code` is served but not drawn (the state tag already names it); `action_kind` and `agent` are not drawn on these boards.
- Month list is this month and five earlier; the contract takes any `YYYY-MM` but serves no list of months with items.
- The v7 `mock/exceptions.mjs` is untouched. Fidelity exceptions in `delivery/features/F-62/fidelity-exceptions.json` are now partly out of date (Facts earned, Proof, VERIFIED, "6 OF 28", This month are drawn again); the design engineer or coordinator should drop those entries before a fidelity run.
- Recurring: the F-63 `useWorkList` already had `limit`, `state` and `total`; only `verified_month` was new. Nothing shared to fix elsewhere.

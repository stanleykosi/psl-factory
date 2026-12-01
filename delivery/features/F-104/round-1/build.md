STATUS: READY
COMMIT: 59059a41d36b81ccdbb87b46722000463e40fd38
BUILDER: builder
LANE: full

## What works
- A ledger source work item (line `finance-ledger/v1`, panel key `incumbent-reference`) draws from `GET /work/{id}/incumbent-reference`: where we are (finding, stage), the source rows, what was observed (with a "Proof attached" download link), the review decision (reviewer, reason in quotes, date), the hold line, and the verified rows (Posting performed No, Authenticity certified No, Reference recorded Yes with the approve date). A value that is not `false` reads "Not recorded". Nulls read "Not recorded". No amount, no Chidi card, no station track, no completeness row, no lineage row.
- Record what you found: "What you found" select (nothing chosen), PNG or PDF proof (FileUpload refuses other types and big files before any request), "Record observation" off until both are set. One press = evidence POST (`quickbooks_verification`, source fields copied from the read, `incumbent_version: null`, `observed_at` = the press) then multipart POST to `.../observations`. A retry after a definite error on step 2 reuses the kept evidence id while `case_revision` is unchanged. A lost answer on step 2 locks until a new `expected_revision` and shows "We couldn't confirm that this was recorded. Check the page before trying again." `lineage_id` null: off with "This source has no lineage yet."
- Approve or reject: evidence radio from `review_evidence` (nothing preselected), required reason (max 2000), one button per `review_options` in order, off with a visible reason otherwise. Both lock while one runs. Result told from the re-read (toast only after the re-read shows the new decision or observation).
- `captureLedgerSource` and `startLedgerWork` exist in `ledgerSourceApi.ts` with unit tests; no page calls them.
- Old v7 `W-42xx` ledger screen is untouched.

## Held
- Duplicate and reference-correction resolutions, recheck/restart, lineage display: F-104B (not drawn; no `incumbent-resolutions` call).
- Start work's "Record source" entry was not changed (spec: only if its request schema lists the line; not wired here).
- Live Django check (criteria 30, 31): NOT RUN. No Finance account with a ledger work item was set up; mock only.

## Deviations from the spec (and why)
- 403 forbidden says only "You can't do this." and then re-reads. The brief's rule (a 403 never shows the server's reason) wins over spec criterion 24 ("plus the server message").
- Panel key confirmed in backend code: `apps/core/factory_api/work.py` lists `finance-ledger/v1` -> `incumbent-reference`; panel URL is `/api/v1/work/{id}/incumbent-reference`.
- The proof link and the forms are drawn below the sections (the Actions slot), so the "Proof attached" link sits under the last section, not inside "What was observed". The shared frame has no link item that can point at an API path.
- The "Review" heading is used for both the decision section and the hold line.
- Mock ids 8101 to 8110 (not the spec's 4201 to 4210); scenarios documented at the top of `mock/ledger-source-live.mjs`; `/__mock/ledger-log` reports the multipart parts received (a browser does not hand its own multipart body back).

## Files
- New: `frontend/src/features/ledger-source/` (`labels.ts` mapper, words and form rules; `ledgerSourceAdapter.ts`; `LedgerSourcePanel.tsx`; `ObserveForm.tsx`; `ReviewForm.tsx`; `ledgerSourceApi.ts`), `frontend/mock/ledger-source-live.mjs`, `frontend/tests/ledger-source-live.test.tsx` (36 tests), `frontend/e2e/ledger-source-live.spec.ts`.
- Changed: `src/api/types.ts` (live types for these operations), `src/features/workspace/lines/index.ts` (one import), `mock/server.mjs` (route + reset + log), `tests/next-config.test.ts` (allow-list line), `tests/ledger-source.test.tsx` (the old "no board string in src" guard skips `features/ledger-source`, one line; the panel names "QuickBooks" from its read).
- Shared code: no shared component or frame change. The shared `useWorkCommand` has no way to run a two-step write; the evidence step is sent in `LedgerSourcePanel` with its own error words (same words as the shared sender). If a second line needs a two-step press, that is worth a shared helper.

## Tests run (in `frontend/`)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- `npx vitest run tests/ledger-source-live.test.tsx`: 36 passed. Related set (`ledger-source`, `next-config`, `mock-contract`, `line-adapter`, `live-work-item`): 434 passed.
- Whole suite `npx vitest run`: 220 of 221 files first time; the one failure was the old ledger guard above, fixed; re-ran it and the related set green. No flakes seen.
- Playwright (system Chrome, temp config outside the repo, ports 4850/4851) at 1440 and 390: 18 tests passed on the first run (8103 to 8110, 403) and the 8101/8102 tests passed on the re-run after a spec fix (6 passed). Includes axe (WCAG 2.2 AA), no side scroll, a 12 s no-POST window, the evidence-then-multipart order, the Approve body, 409 on 8110, 403 words.
- Fidelity tool and `delivery/checks.sh` not run (per brief). Servers on 4850/4851 stopped.

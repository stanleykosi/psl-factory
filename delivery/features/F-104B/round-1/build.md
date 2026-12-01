STATUS: READY
COMMIT: b77cea1e99fc32ee69463fa690c6c84bce41a0e5
BUILDER: builder
LANE: full

## What works
On `/work/{id}` for a ledger source (branch fe-connect-1-ledger-duplicates-live):
- Lineage row ("New · no predecessor" / "Continues an earlier capture · <reference when that claim is served>"), no ids drawn.
- Duplicate card (board text, "Nothing was posted." once, Compare rows: this capture and the other, or "You can't see the other capture."), and the resolve form (tick captures, Keep radio, What kind, Reference as a Select of the ticked captures' own references, What you checked 4000, Reason 400). Nothing is chosen at first; the button says why it is off.
- Propose = evidence call, re-read, then the propose call with `evidence_id` and `predecessor_id` derived from the highest-version packet of that reference. "Proposed" only from the re-read. 422 keeps and reuses the evidence; 409 re-reads and makes new evidence on the next press; a lost answer re-reads, and with no result locks the card until the case revision moves.
- Packet cards (kind, version, members, state) with Note + Confirm / Return / Withdraw (never reviewed), Withdraw only (confirmed), none (returned / withdrawn). Per-card lock; double press sends one pair.
- Rejected sentence (only with `can_observe`), Re-check on a verified source and Restart when `ctx.state` is cancelled (reason 1 to 2000; body = action + readback tokens + reason; inputs hold only `reason`). Result told from the re-read, toast via `useToastWhen`.
- Resolutions read failure: one Callout with Try again inside this block; part 1's panel still draws.

## Held
- Live Django check (acceptance 30, 31): not run (optional in the brief; no seeded duplicate data for it). Whether the evidence call moves `case_revision` is therefore still unknown; the page re-reads between the calls so it works either way.
- Amounts, capture dates, "LED-nnnn" labels, "Open LED-0049": not served, not drawn (D-182).
- Who may propose or review: no flag in the read (Question 4); forms show to everyone who can read the case and the server refuses.

## Decision for the coordinator
- 403 on a review shows "You can't do this." plus the server's message (spec acceptance 15, the independent-reviewer rule). On propose, Re-check and Restart the 403 reason is hidden, per the brief. Flip `showForbidden` in `LedgerResolutionActions.tsx` if you want it hidden everywhere.

## Spec vs code
- Part 1 already puts `Actions: LedgerSourcePanel` on the `incumbent-reference` adapter, so this feature registers `{...ledgerSourceAdapter, read (delegating), Actions: LedgerResolutionActions}` after it and renders part 1's panel inside its own (between the duplicate/lineage block and the forms). Part 1's `src/features/ledger-source/**` is unchanged (`git diff --stat origin/main -- frontend/src/features/ledger-source` is empty).
- `LineContext.state` already exists on main, so Restart is drawn.
- Re-check/Restart show the reason field and button together (spec write 3), not a button that opens the field.

## Shared files touched (one line each)
- `src/features/workspace/lines/index.ts`: one import line at the end of the block.
- `tests/next-config.test.ts`: `ledger-resolution.mjs` on the mock allow-list.
- `mock/server.mjs`: import, route mount, reset call.
- `src/api/types.ts`: live types only.
- Old guards narrowed: `tests/ledger-source.test.tsx` ("no board string in src" skips `features/ledger-source-resolution`, which carries the board's "re-check reopens" sentence); `tests/ledger-source-live.test.tsx` (8105 no-Correct check allows the new sentence).

## Mock
`mock/ledger-resolution.mjs`, work ids 9100 to 9113 (9101 duplicate, 9102 other not served, 9103 pending, 9104 confirmed, 9105 returned, 9106 withdrawn, 9107 verified, 9108 cancelled, 9109 rejected, 9110 409 first, 9111 read 404, 9112 rejected cannot observe, 9113 plain, 9100 continues). Scenarios: status numbers, w403 (independent-reviewer words), w403csrf, w409, w413, w415, w422, w429, w503, w500, wdrop, wdrop0, noop, r429/r503 (resolutions read only). The mock refuses a propose that leaves out the conflicting capture (sample rule, 422).

## Tests run (from frontend/)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- `tests/ledger-resolution-model.test.ts` (10) and `tests/ledger-resolution-live.test.tsx` (31): pass. They cover acceptance 1 to 25 apart from fake-timer 60 s (a 200 ms quiet wait is used) and the live-API items.
- `tests/ledger-source*`, `tests/next-config.test.ts`: pass.
- Playwright `e2e/ledger-resolution.spec.ts` via system Chrome on a production build (Next 4840, mock 4841), 1440 and 390: 12 passed, axe clean, no side scroll, zero POSTs after load and a 12 s window. Screenshots checked by eye at 390 (form filled); no fidelity run (per the brief).
- WHOLE `npx vitest run`: 237 files, 5316 tests, all pass.
- Servers stopped by PID; worktree clean and pushed.

## Recurring issue for the coordinator
- Registering a second `Actions` over an existing line adapter by spreading it copies `read`, so a test that patches the first adapter's `read` stops working. I delegate `read` at call time; any later extension of F-104-style adapters should do the same.

STATUS: READY
COMMIT: e65d4ab534e1c5ec85141673cef7ea4a5c4b8fde
BUILDER: builder
LANE: full

## Summary
- engagement/v1, planning/v1, rfp-response/v1 and commercial/v1 are now startable in Start work (registered in FORMS) and open /work/{id}.
- planning and commercial use the F-92 engine (no engine change). engagement (oneOf without a mode const) and rfp-response (nested payload, matrix array) are custom forms in start-work/lines/.
- Engagement: if the project's engagement-intake has a capture, the body is {capture_id}; otherwise route + source record (+ won bid decision on route A, optional) from engagement-intake.
- RFP response: three optional records, three sources, add/remove matrix rows; body is exactly intake.payload with null for empty records.
- Shared changes: SourcePicker gets an optional emptyText; engine record controls now say "Nothing to start from yet on this project."; features/engagement/model.ts exports ROUTES.

## Held / not done
- Playwright was NOT run: Chromium is not installed on this machine (no ms-playwright cache). e2e/start-work-pmo-lines.spec.ts is written (1440 and 390, with axe) but unrun; run it where a browser exists.
- No live Django check (skipped as instructed). Work pages for mock ids 13901-13904 are not mocked; tests check the redirect URL only.
- Engagement/RFP forms follow the generic pattern (no boards). No design-fidelity run (brief says not to).

## Validation
- npx tsc --noEmit: clean. npx eslint . --max-warnings 0: clean.
- tests/start-work-pmo-lines.test.tsx: 15 tests (bodies, missing fields, 422 mapping, empty source) pass.
- Full npx vitest run: 5675 pass; 2 failed: start-work-live chooser list (fixed, now passes) and mock-contract W-1003 (passes alone; load flake under heavy machine load).

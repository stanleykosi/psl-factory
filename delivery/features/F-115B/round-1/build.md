STATUS: READY
COMMIT: 7c3aa6c3f981564b34efd90e07b89f3b32e34122
BUILDER: builder
LANE: full

## Summary
- The hypercare panel now draws three controls after F-115's sections, each only when the reads allow it: Log an observation (`POST /work/{id}/stability`), Set the criteria (`POST /work/{id}/stability/criteria`) and Review the draft (`POST /setup/{case}/policy-configurations/{id}/review`).
- Nothing is prefilled or defaulted (never 0). Not known is sent as null. Proof is chosen from the read's `proofs[]`. The review shows only the one step the policy read offers; revoke is never offered. "Make these the hypercare criteria" asks first.
- Results are told only from a re-read, as toasts (no success Callout). Errors show as a Callout above the pressed form through `useWorkCommand`. One request per press, no retry, and a lost answer locks the form.
- No release form, no file upload, no `verify_sample`, no note, no `issue_clearance`.

## Changes (all under `frontend/`)
- `src/features/hypercare/hypercareForms.ts`: validation, bodies and command descriptors. `ObservationForm.tsx`, `CriteriaForm.tsx`, `CriteriaReview.tsx`, `HypercarePress.tsx`, `useCriteriaPolicy.ts` (policy read, up to 4 pages): the forms.
- `HypercareActions.tsx`: draws the forms after the issues and next sections. `hypercareAdapter.ts`: adds `commands`.
- `mock/hypercare-record-live.mjs` (ids 8901 to 8914), registered in `mock/server.mjs` and listed on one line in `tests/next-config.test.ts`.
- Tests: `tests/hypercare-record.test.tsx` (29), `e2e/hypercare-record.spec.ts` (1440 and 390, axe).
- F-115 tests adjusted: `tests/hypercare-live.test.tsx` and `e2e/hypercare-live.spec.ts`. They said "Log an observation" and "Not known" must be absent, and the new form now draws both. Scoped the "Not known" checks to the Criteria section and dropped "Log an observation" from the hidden-words regex.
- Nothing under `workspace/` or `work-item/` changed.

## Held (nothing drawn, and why)
- Reviewer who is not a drafter: the policy list is read only when `can_draft_criteria` is true. A reviewer without that grant sees no review step, because no read tells us earlier that they have one.
- Draft id: `useWorkCommand.run` does not hand back the 201 body, so the draft is found as the newest draft or validated item that was not in the list before the press. The review sends the item's real id.
- Dialog date phrase ("They take effect from ..."): the policy read does not give `effective_from`, so it is omitted as the spec allows.
- Release form (F-113B), `issue_clearance`, `verify_sample` and uploads are out of scope, as the spec says.

## Spec and code differences
- The mock work ids are 8901 to 8914, not 4301 to 4313 (assigned range).
- A metric's owner must be one of the confirmation owners. The backend (`validate_reference`) enforces this, so the form checks it too.
- A stale rule arrives as 409 `stale_version` in the mock. The backend raises `ValidationError('STALE_VERSION: ...')`, which may come as 422. The form clears the metrics for either.

## Acceptance criteria
All 25 are covered by unit, vitest scenario or e2e tests, except 24: the live Django check was not run (see Tests).

## Tests run
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- `npx vitest run` (whole suite): 232 files, 5225 tests, all pass. This includes `next-config`, `mock-contract`, `line-adapter`, `live-work-item` and the F-115 files.
- Playwright through system Chrome on 4840 and 4841: `hypercare-record.spec.ts`, 6 of 6 pass at 1440 and 390. This includes axe, no sideways scroll, a 44 px button, one request on a double click, and the exact request paths.
- Not run: the F-115 e2e after my small edit, the live Django check (AC 24) and the fidelity tool (brief).
- Shared code: `useWorkCommand` always sets a "Done. This item is now ..." success notice. Forms that tell success from their own re-read have to ignore it. The coordinator may want a way to switch it off.

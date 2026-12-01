# F-140 Start work: the delivery lines

Lines: `delivery-release/v1`, `delivery-hypercare/v1`, `delivery-go-live/v1`, `delivery-archive/v1` (its `inventory`), `delivery-handover/v1`, `delivery-closure/v1`. All start from a delivery `dossier_id`; some add `inputs` evidence ids (see `factory_go_live.KINDS`, `factory_handover.FIELDS`, `factory_closure.FIELDS`, `factory_archive.INVENTORY` and `intake_sources.py`).
Boards: no SCR-04 line board; use the generic form pattern.
Mock id range: 14000–14099. Mock file: `frontend/mock/start-delivery-lines.mjs`.

## Why
In the demo, Start work lists these lines but shows them as "Not available here yet. Open it in the full form." (`LineChooser.isStartable` is false because no form is registered in `frontend/src/features/start-work/lines/index.ts`). The backend can start every one of them through `POST /api/v1/work` (`apps/core/factory_api/intake.py` `STARTS`), and each one already has a live work item page (its adapter is registered in `frontend/src/features/workspace/lines/index.ts`). This feature closes that gap so every line runs end to end from the product: Start work, then the work item page.

## Contract (the code is the contract)
- Line list: `GET /api/v1/lines` (served `request_schema` per line, `project_options_url`, `submit_url`).
- Projects: `GET /api/v1/lines/projects?line=`.
- Record choices: `GET /api/v1/projects/{case_id}/intake-sources?line=&field=` (`apps/core/factory_api/intake_sources.py`, `source_choices`), or the project's `workflow_intake_url` where that is how the line's sources are served (see `WORKFLOW_INTAKE` in intake.py).
- Start: `POST /api/v1/work` with exactly the line's schema branch (`START_INPUT`).

## Acceptance criteria
1. Every line listed below shows as a choice (not "Not available here yet") in Start work for a person the backend lists it for, on desktop and phone.
2. Choosing it opens its form: project picker, then the line's own record and value controls, built from the served `request_schema`. Prefer the F-92 engine (`engineForm` in `start-work/engine/`, as `lines/pmoChange.ts` does). Extend the engine only where a schema shape needs it (for example a `oneOf` branch, or nested `inputs` objects), keeping existing lines' behaviour unchanged. Use a custom form only when the engine cannot express it, as `pmoFinance.ts` and `receivedBid.tsx` do.
3. Record controls list choices from the served sources; a control whose parent is unchosen waits; an empty source says plainly that the project has nothing to start from yet.
4. Required checks, server 422 field errors mapped to their controls, 409 "This project changed since you opened it.", 403/404 the shared wording, a lost answer locks — the shared Start work shell already does this; do not reimplement it.
5. On success the drawer goes to the new work item (`/work/{id}`), as the other lines do, and that page opens with the line's existing adapter.
6. Where a board exists for a line (listed below), follow its words, field order and layout. Where none exists, follow the generic Start work form pattern the change and escalation lines use.
7. Mock: add these lines to the mock `GET /lines`, their sources and a `POST /work` reply in a new `frontend/mock/<name>.mjs` (ids in your range), so the Playwright spec and unit tests run offline.
8. Tests: unit tests for each line's body (exactly the schema branch, nothing extra) and missing-field checks; a Playwright spec that starts one line of this feature at 1440 and at 390 against the mock.
9. Nothing is invented: labels come from the boards or plain words for the schema field; no business rule, approver or amount is assumed.

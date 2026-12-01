STATUS: READY
COMMIT: fd780bd3346122c13aa465e8a49b8f596dd400ca
BUILDER: builder
LANE: full

## What works
- Release gates, Hypercare, Go-live acceptance, Handover to Support, Closure and Archive now start from Start work through POST /api/v1/work and go to /work/{id}.
- Five lines use the F-92 engine (`start-work/lines/deliveryLines.ts`): delivery record, then the line's optional evidence and template (nested `inputs.*` already worked in the engine), plus the required Reference. Evidence inputs left empty send null, as the schema serves them.
- Archive is a custom form (`lines/deliveryArchive.tsx`): the served `inventory` is a map with no fixed keys. It reads the project's own kinds from the `inventory.<kind>` fields of intake-sources, draws one optional picker per kind and sends each as an id or null.
- An empty delivery-record source says "This project has no delivery record to start from yet." Parents, 422 mapping, 409/403/404 wording and uncertain-lock come from the shared shell, unchanged.

## Shared code touched (all additive)
- engine `labels[...].empty` -> `EngineField.empty` -> `SourcePicker emptyText` (record control empty words).
- `useStart` project change: a `projectBound` name ending in "." clears every value under that prefix (archive's `inventory.`).
- `lines/index.ts`: imports and `...deliveryLines, deliveryArchive,` on its own line in a now multi-line FORMS (F-139/F-141 merges will touch that array).
- `mock/start-live.mjs`: imports `start-delivery-lines.mjs` and spreads its schemas, lines, project set and source rows; `finish` takes `lineKey` so the start answers the line's own work id (14001-14006). One line added in `tests/next-config.test.ts` allow-list.

## Held / notes
- Nothing held. The live schema for archive is not engine-drawable (no `properties`), hence the custom form. The mock's /work/14001... pages are not served (the e2e checks the URL only); on the real backend the existing adapters open.
- Backend code is the contract: reference is required for all six (not in DERIVED_REFERENCES); the spec did not mention it.
- No Django check run (skipped as told).

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/start-delivery-lines.test.ts` (27): registration/startable, body validated with ajv against the served schema, missing checks, 422 name map, archive kinds guard.
- Playwright `e2e/start-delivery-lines.spec.ts` at 1440 and 390 on ports 3142/4142: 6/6 pass (chooser shows all six, go-live start with required checks + axe, archive start). Playwright browsers were not installed on this laptop, so I ran with system Chrome through a temporary config (deleted, not committed).
- Whole `npx vitest run`: 5688 pass; 1 failure in `tests/live-work-item.test.tsx` under load (three vitest runs at once), passes alone with next-config and start-work-engine-ui.

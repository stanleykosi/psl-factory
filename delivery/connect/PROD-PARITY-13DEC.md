# Production vs local policy parity (13 Dec 2026)

Read-only look at production (Django shell, no writes, no secrets printed) against the local demo database `psl_demo7`
(newest demo database; see "Which database" below). Production snapshot is in `delivery/connect/parity/prod-policy-13dec.json`.
Read scripts: `delivery/connect/parity/dump_policy.py` and `dump_flow.py`. Apply script: `manage.py copy_policy_snapshot`.

## What production looks like

- 7 projects: 3 operational (`6f03461b`, `776f0eb1`, `1becd2c0`) and 4 synthetic. Only 28 line profiles plus identity/signature items are configured, on the 3 operational projects.
- `776f0eb1` and `6f03461b` carry the same line settings. `1becd2c0` has the same values, plus newer revisions that were validated but never activated (harmless duplicates).
- Locally: 37 projects, all synthetic, 95 policy components, but none of the three production gates below.

## Differences, most flow-affecting first

| # | Setting (key) | Production | Local before | What it changes | Lines it can stop |
|---|---|---|---|---|---|
| 1 | Department hand-off reviews: which department sources Tola may review (`OPS.specialist_source_reading`) | Active. 108 processes (F01-F45, P01-P63), 8 specialists A01-A08, 11 source kinds incl. `native_station_projection`, `coordinate_specialists` on, Finance import checks on, model set | Not configured | With it, a hand-off from a department source is queued for specialist review and the next person cannot consume it until findings are back. Without it, demo cases skip the review entirely | Every Finance process that still has a station (28 of them, F02-F45 except F34), see below |
| 2 | Hand-off station switch (`OPS.factory_native_station_execution`, process-handoff/v1) | Enabled, 12 steps, 35 child records, 650 tokens reserved per decision, 1,000,000 allowance | Not configured, so `enabled_for()` was always false and no hand-off was ever enrolled | This is why "in-work source reviews" never appeared locally: the stations were never created | Same as 1 |
| 3 | Token allowance on each line (`max_tokens` on every `OPS.factory_*_execution`) | 1,000,000 now. Revision 1 was 16,000 (hand-off station), 20,000 or 30,000 elsewhere; that revision was superseded on 11 Dec | 20,000 / 30,000 / 50,000 | A work item copies the allowance when it starts and keeps it. Production still has works with 16,000 (1), 20,000 (1), 150,000 (1) from the old settings. A 16,000 allowance at 650 per decision is about 24 reads, then `BUDGET_EXHAUSTED` | Any line started before 11 Dec on production; locally every line, since 20,000-50,000 is far below production's |
| 4 | Decisions reserved per call (`tokens_per_call`) | 100 on lines, 650 on hand-offs, 5,000 on weekly report (rev 2 of one project) | 100 | Sets how fast the allowance runs out | Hand-offs, weekly report |
| 5 | Line provider (`provider`) | `governed_factory_v1` (real model) | `synthetic_factory_v1` | Local lines never call a model; production waits on the model and fails closed when it is unavailable | All lines (kept local on purpose, see "Not copied") |
| 6 | Operational vs synthetic projects (`Case.synthetic`) | Real projects are not synthetic | All local projects are synthetic | Synthetic projects skip the specialist policy check when none is active and use `OPENROUTER_MODEL` from the environment. The environment variable is set on production and unset locally | Every hand-off review |
| 7 | Minutes line (`OPS.factory_minutes_execution`) | max_steps 40, depth 1, lease 120 s, extraction `tola_notes_v1`, allowance 1,000,000 | 60, 3, 30 s, `synthetic_meeting_v1`, 50,000 | Lease and depth change when work is retried or parked; production blocks with "Current configured notes required" when the source is older than `max_age_seconds` (86,400 s) | Minutes (one production work is blocked on this today) |
| 8 | Notes/source age (`max_age_seconds`) on Finance hand-off line (`OPS.factory_execution`, pmo-finance) | 86,400 s (1 day) | 604,800 s (7 days) in 5 projects | Old completion evidence is accepted locally for a week, but blocked after a day on production | Milestone to Finance |
| 9 | Coordinator (`OPS.factory_coordinator`) | `openrouter_coordination_v1`, 2,048 characters. The switch `PSL_OPENROUTER_COORDINATION` is not set on production, so it is inert there | Not configured | None while the switch stays off | None today |
| 10 | Role names in `D05.decision_action_matrix` | "PMO Lead" | "Head of PMO" in 18 local projects | Decision authority resolves against role names | Return/assignment decisions |
| 11 | Signing and identifiers (`D11.engagement_assignment`, `D11.project_identifiers`, `D11.client_signature_contract`) | `allow_synthetic: false`, real namespaces and methods (email, signed PDF) | `allow_synthetic: true`, synthetic namespace | Local would accept synthetic signers and identifiers that production refuses | Engagement, SOW signature |
| 12 | Finance and document policy (D03, D06-D08, D12-D14, F01/F07/F18/F35, BU, schedules and more: about 106 components) | None of these exist on production | Seeded for demos | Invoice, receipt and Finance runs pass locally and hold on production (next section) | See below |

Not in the table because they were identical: `enabled`, `definition`, `required_evidence_kinds`, `max_children`, `max_steps` on the other lines, `review_role` (Finance only on pmo-finance and accounts).

## What would still stop a line on production today

Checked against `origin/main` (the hidden reviews were removed from all PMO steps and from the milestone hand-off to Finance, F34).

1. **Finance hand-off reviews remain on 28 processes**: F02, F04, F05, F06, F08, F10, F11, F14, F15, F19, F20, F24, F25, F26, F27, F28, F31, F32, F33, F35, F36, F37, F38, F40, F41, F42, F43, F45. They are all in the production specialist list and the station switch is on. Of these, **F32 (receivable paid/unpaid tracking)**, **F33 (project progress for recognition)**, **F36-F41 (cash)** and **F45 (billing-period coverage)** are next to the invoicing flow. Main's code has not removed them; a decision is needed for each (remove as for F34, or keep).
2. **The invoicing flow has no policy on production.** None of the components these operations need exist on any production project:
   - `invoice.prepare.signed_sow` / `.uat` / `.completion`: D12 contract version, currency and amount basis, stage terms, UAT/completion billing predicates.
   - `invoice.price`: D08 effective price rules, tax tier and rounding.
   - `invoice.adapter_effect`, `finance.invoice.issue/deliver/correct/correction_deliver`: D08 adapter contract and duplicate/correction rules.
   - `finance.invoice.identity`: D08 obligation namespace.
   - `invoice.schedule`: D08 billing calendar (also missing locally, so the new "due the same day" flow has no calendar rule to read locally or on production; check what the branch expects).
   - `receipt.verify` / `receipt.allocate`: D14 receipt source, recorder authority, allocation rule.
   - `billing.release_control_evaluate`: D03 verified billing statement and release-control references.
   - `payment.assess`, `payment_exception.decide`: D13 rules, authority role, principals (missing both locally and on production).
   - `ops.native_finance_receipts`, `ops.finance_receipt_followup`: missing both places.
   These are business values; they must not be invented. Locally the demo seed fills D08/D12/D14 so local invoice runs pass where production holds. Only 11 of 96 registered operations are fully satisfied on production.
3. **Allowance already spent on old works**: the production works that started under 16,000/20,000 keep that cap whatever the settings say now. They need a new work, not a settings change.
4. **Blocked and waiting production works** (13 Dec): one minutes work blocked on "Current configured notes required" (source older than a day or missing); one delivery-release work waiting for source-owned design, test and UAT evidence (a normal wait).
5. `PSL_OPENROUTER_COORDINATION` is unset on production, so coordination stays off even though the coordinator is configured.

## What was applied locally

`manage.py copy_policy_snapshot` on `psl_demo7` (not `psl_fresh`), through the Setup services (reference, draft, validate, activate; audited and versioned): 37 projects.

- 111 created: station switch, specialist source reading and coordinator on every project (37 each). After this, `enabled_for(case, 'F02')` is true on every project.
- 67 updated: allowance 1,000,000, step/lease/age values from production on existing line profiles. Provider and extraction provider stay synthetic.
- 44 held (not changed): a line profile is skipped when that project has open work on the line, because changing it makes the open work stop with "policy changed, revalidate". Re-run with `--include-in-flight` once those demo works are finished.
- 0 failed. Second run changed nothing (178 same, 44 held).

Which database: the backend on port 8040 currently runs against `psl_fresh` (the test database), not `psl_demo7`. Local demo screens on 8040 will not show the new settings; to see them, restart that backend with `PGDATABASE=psl_demo7`. Nothing was written to `psl_fresh`; the command refuses it without `--allow-test-database`.

## Not copied, on purpose

- Provider stays synthetic locally. The production provider calls a live model; local has no `OPENROUTER_MODEL` or key, so with the production settings a synthetic project's hand-off review has no model to read with and will wait locally. That is the same wait production has when the model is down, but local cannot clear it without a mocked model.
- Role principals (`D05.role_principal_assignments`), signature contracts and identifiers (real people and parties).
- Finance/document policy values (no production values exist; none invented).
- The coordinator "data scope" string is a code constant, applied from `adapters.factory_planner_contracts.DATA_SCOPE`.
- Secrets, API keys and environment values: only whether the switches are set was read.

## Repeating it

```
# preview, validates the real path and rolls back
PGUSER=psl PGHOST=127.0.0.1 PGPORT=55433 PGDATABASE=<demo db> PSL_ENV=development .venv/bin/python manage.py copy_policy_snapshot --dry-run
# apply (add --include-in-flight, --add-missing, --governed-provider, --case <id>, --actor <username> as needed)
... manage.py copy_policy_snapshot
```

The command refuses to run unless `PSL_ENV=development` and no Railway variables are present. Refresh the snapshot by re-running the two read scripts on production (command at the top of the task) and rebuilding the JSON.

# F-142 Refusals with a next step, reference hints, and "Record their decision"

API 1.29.0 (branch be-start-contract, then main). The design engineer asked on 1 Dec: "errors like this should have a link to where they can do the action as well". Example: Start work on "Prepare an RFP response" for Yaba Learning showed only "Log this case RFP intake first".

## 1. Start work refusals (all lines)
`POST /api/v1/work` (and the minutes upload route) now answer a refusal with `{code, message, next?}`. `next` is one of:
- `{action: "start_line", line, case_id}`: a link that switches the Start work drawer to that line with that project chosen. For `received-bid` that is the received bid line, e.g. "Log the received RFP for Yaba Learning".
- `{action: "open_work", work_id}`: a link "Open the existing work" to `/work/{id}`. It closes the drawer.
- `{action: "ask_person", name, role}`: no link. Say "Only <name> (<role>) can start this", or "Only the person who started it can continue it" when name is null.
- `{action: "open_project", case_id}`: "Open the project" to the project page.

Codes (see apps/core/factory_api/refusal_codes.py): rfp_intake_missing, engagement_missing, existing_work, other_initiator, idempotency_conflict, existing_work_changed, stale_version, planning_packet_stale, engagement_source_missing, meeting_exists, meeting_reference_mismatch, meeting_version_unknown, commercial_intake_stale, commercial_intake_invalid, reference_invalid, bu_inputs_invalid, leadership_selection_not_allowed, schedule_evidence_invalid, storage_unavailable, meeting_version_stale, setup_required, action_unavailable.
- Show a plain, short sentence per code, written in the product's voice. Show the server message only where no sentence of ours exists. 403s still never show the server's reason.
- Put the next-step link inside the problem callout, after the sentence.
- A code with no `next` shows only the sentence.

## 2. Reference hints
schedules, ppe and pmo-finance serve `pattern` and `maxLength` on `reference`. Check them before sending. Show the hint "Letters, numbers, dot, dash, colon or underscore. No spaces." under the box. Minutes' reference is now optional: when a meeting is chosen, prefill it from the meeting and say so.

## 3. Record their decision (work item pages)
`GET /api/v1/work/{id}/staff-records` returns `steps[]` (`for_role`, `label`, `status`, `can_record`, `recorders`, `held_reason`, `url`, `action`, `verdicts`, `channels`) and `records[]` (with `label` "Recorded by <staff> for <role>"). `GET /work/{id}` has a compact `staff_records`.
- On the change, go-live and handover work pages, each step that waits on a no-login role shows "Record <role>'s decision" (or receipt). It opens a form with these fields:
  - verdict (from `verdicts`)
  - who reported it (name)
  - when
  - how it was received (`channels`)
  - proof: required, using the existing upload-to-evidence route
  - an optional note
- `POST /work/{id}/staff-records` with `action: record_change_decision` for change. Go-live and handover keep their existing routes (`url`); use them.
- If `can_record` is false, show the `held_reason` or who may record it (`recorders`). Never a dead button.
- Recorded history reads "Recorded by Tunde for Engineering Lead · 1 Dec, by email" with a link to the proof.
- Writes follow the usual rules: one request per press, a lost answer locks, success only from the re-read, and toasts (`useToastWhen`), never a success Callout.

## Tests
Unit tests for the code-to-sentence/link mapping, the reference check and the staff-record form (body and required proof). Mocks in `frontend/mock/` (ids 14200–14299). A Playwright spec at 1440 and 390: a refusal with a link, and recording an Engineering Lead decision.

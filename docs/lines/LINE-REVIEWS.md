# Line reviews — the "why" behind each line's changes

Each line gets a section written with [LINE-REVIEW-PLAYBOOK.md](LINE-REVIEW-PLAYBOOK.md) steps 1–3, **before** code changes. It records where the line starts, what it used to ask for and what it asks for now, what was merged, and what is held for PSL.

## 1. Log a received bid
- **Starts:** the PMO Lead logs a bid that arrived. This is the only place a reference is typed (the bid reference); every later line inherits it.

## 3. Costing and commercial submission
- **Fixes made while testing (#270–#283):**
  - Each station shows one turn label.
  - SOW review sections open like the SOW, with no download needed.
  - Client signs follows the board.
  - "Asked for changes" sends the SOW back to Tola for a new version (D-230).
  - Sending the SOW is optional; the PM records that it was sent and records the client's answer (D-233).
  - The evidence age check doesn't stop an approved line (#282, #283).

## 4. Engagement identity and planning handoff
- **Starts:** after the SOW is signed, on the won project.
- **What changed:**
  - A Costing-line win counts as the won bid.
  - The win and the award letter are pre-selected.
  - No typed Reference: the reference comes from the bid (#285).
- **Duplication found:** the PMO Lead had to "confirm the PM" again even though the PM was already assigned to the project.
  - **Decision (design engineer, PSL to confirm):** one company-wide rule. The PMO Lead assigns the PM, and the PM does everything else, including the project ID. A project that already has a PM skips the confirmation.
- **Asked one at a time:** start date, then client contact, then brief. These become one form with everything shown up front.
- **Factory stop found on a copy of live:** the final verify was refused by a database check. Fix in progress (round 2).

## 6. Log an issue
- **Duplication found:**
  - "Record an issue" on the project tab and "Chase an open issue" in Start work were two steps for one job.
  - The issue picker had no source.
- **Decision:**
  - One Start work line, "Log an issue", records the issue and starts the follow-up straight away.
  - Issue numbers are automatic (ISS-001).
  - Date fields use the date component.
  - The project Issues tab links the project's workbook (link or upload). Any issue added or changed there syncs and starts the follow-up.
  - Kind is a choice (Bug, Enhancement, Feedback, Other… with a short text). Engineer assigned is a multi-choice picker of the project's people who can own issues, the same set the follow-up uses as owner; imported workbook rows keep their text as it is.
  - Module becomes a picker from the project's modules once Request a change (#288) lands its /projects/<id>/modules endpoint. Until then it is optional text.

## 7. Request a change
- **Duplication found:** the "Log a change" drawer on the project plus a Start work line with an unrecognisable name. The Module field was free text.
- **Decision:**
  - One Start work line, "Request a change". Choose the project, then "Add a module" or "Change a module" (picked from the project's real scope modules).
  - Pressing it records the change and starts the line.
  - The project's module list updates only when the change is closed with signatures, and history is kept.
  - The Changes tab is a list only.
  - **PSL to confirm:** how a change with a price or timeline impact is re-priced.

## 8. Formal minutes and action handoff
- **Starts:** a meeting was held on a project (client or internal). The PM records it from Start work, "Minutes after a meeting". No other "record a meeting" entry exists for ordinary meetings (the meetings route is used only by the closure retrospective), so there is nothing to merge. The project Actions tab already lists the actions that come from confirmed minutes.
- **What the start form asks, and what we already know (found 9 Dec on a copy of live, AMG):**
  - Reference: typed. The meeting's reference should be automatic (MTG-001, like ISS-001). Decision: derive it; ask only when updating an earlier meeting.
  - Template: a picker that is empty on AMG (no minutes template exists on live). Decision: PSL's minutes layout is an organisation template, copied to every project like the SOW template, and chosen automatically (one choice, so no picker).
  - Meeting picker: only needed to update earlier minutes; relabel as optional.
  - Notes file and audience: genuinely needed.
- **Tola:** live policy has no extraction provider, so Tola suggests nothing and the PM would type every decision and action. A real model (OpenRouter, as Weekly report and the SOW writer use) exists; reading notes with exact quotes is feasible. Tola's suggestions stay proposals the PM confirms. PSL to confirm that a model may read meeting notes.
- **Gap found:** the confirm station (decisions, actions, owners, due dates) has no screen in the app. The API exists and the station is a read-only panel. The PM cannot reach verified in the app until this form exists. The API also asks the PM to type a reference and a reason for every action; those should be derived (ACT-nnn) and optional.
- **Actions hand-off:** confirmed actions are created in the project action list (the board's verified output). They do not become issues; Log an issue is a separate job. No duplication, no dependency on line 6.
- **Client-facing:** live has no recipient grants or storage rule and no minutes publisher, so a client-audience run cannot send. Follow D-233: the PM records that the minutes were sent (who, how, where, when) and optionally the client's answer. Sending rules are not invented.
- **Rework:** a reviewer returning the draft goes back to Tola for a new version with history (D-230 pattern); to be proved in the dry run.
- **Held for PSL:** whether a model may read meeting notes; who sends client minutes when sending is set up.

<!-- Lines 2, 5, 8, 9, 10 (design engineer) and 11–18 (backend engineer): add a section when you start the line. -->

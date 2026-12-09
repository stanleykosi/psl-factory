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

## 7. Request a change
- **Duplication found:** the "Log a change" drawer on the project plus a Start work line with an unrecognisable name. The Module field was free text.
- **Decision:**
  - One Start work line, "Request a change". Choose the project, then "Add a module" or "Change a module" (picked from the project's real scope modules).
  - Pressing it records the change and starts the line.
  - The project's module list updates only when the change is closed with signatures, and history is kept.
  - The Changes tab is a list only.
  - **PSL to confirm:** how a change with a price or timeline impact is re-priced.
- **Dry run on a copy of live (AMG, 9 Dec, round 3), as the real staff users, with the real background worker:**
  - Start before the plan is agreed is refused: "This project's plan isn't agreed yet. Finish Planning first, then request changes." with a link to start Planning. The baseline will come from the Planning line (line 5); until it exists the copy was given an unsigned stand-in baseline (plan, costing, SOW).
  - Assess impact (PM): passed.
  - Decide: HELD for the design engineer. "Who decides changes isn't set for this project yet. The PMO Lead sets the Product and Engineering deciders in Who does what." with a link; one person holding both roles shows its own plain sentence. Stood in on the copy only: the PM holding PM, Product and Engineering with an eligibility window.
  - Authorise (PM) and Change notice: the notice layout, recipients and storage need no per-project set-up any more. A plain organisation template ("Demo template — PSL to replace") is copied to the project and chosen automatically; the PM who starts receives the notice and the go-live note in the internal inbox, stored internally for 30 days. The PMO Lead reviews the notice; the worker then carried on by itself, with no Continue.
  - Execution evidence (PM), Go-live note (PMO Lead reviews), Close with signatures (PM) and Verify closure ran to verified; the module list showed "Added by CR-001".
  - Sending to the client by a PM record, as for the SOW and minutes, is **not built** for this line: the signed closure, its signature binding and the applicability record all require a delivery receipt, so removing the receipt is a change to the signed-closure model. Held until PSL names client recipients.

<!-- Lines 2, 5, 8, 9, 10 (design engineer) and 11–18 (backend engineer): add a section when you start the line. -->

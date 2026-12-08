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
- **Dry run on a copy of live (AMG, 9 Dec), as the real staff users:**
  - Start (chealsea, PM) works. A project won on the Costing line has **no baseline** (`pmo_baseline` has 0 rows on live), so the change could not be assessed. Start now says so in plain words and records nothing. Costing's own record says the signed baseline is not adopted, so I did not invent one. **PSL to confirm** how a signed SOW becomes the baseline.
  - Assess impact works for the PM.
  - Decide: the project has **no Product or Engineering decider** in Who does what, no one besides the PM holds the change decision permission (the CEO, CTO and PMO Lead cannot decide), and one person holding two roles needs an owner eligibility window. **PSL to confirm** who decides.
  - Change notice: the project has **no notice layout** (project artifact template) and no document recipients or storage and retention rule. These are shared document setup, not specific to this line. After setup, the PMO Lead reviews the notice and the PM presses Continue.
  - Execution evidence (PM), Go-live note (PMO Lead reviews), Close with signatures (PM) and Verify closure all ran, and the module list then showed "Added by CR-001".

<!-- Lines 2, 5, 8, 9, 10 (design engineer) and 11–18 (backend engineer): add a section when you start the line. -->

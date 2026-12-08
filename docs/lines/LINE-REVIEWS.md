# Line reviews — the "why" behind each line's changes

Each line gets a section written with [LINE-REVIEW-PLAYBOOK.md](LINE-REVIEW-PLAYBOOK.md) steps 1–3, **before** code changes. It records where the line starts, what it used to ask for and what it asks for now, what was merged, and what is held for PSL.

## 1. Log a received bid
- **Starts:** the PMO Lead logs a bid that arrived. This is the only place a reference is typed (the bid reference); every later line inherits it.

## 2. RFP response and project handoff
- **Starts:** it does not start by itself. Logging a bid records it only. The PMO Lead then assigns the project manager, and that assignment starts the Costing line for the PM (`start_bid_work`). RFP response had to be started by hand, on any project, from Start work.
- **Asked for what we already know:**
  - a typed **Reference** (the bid already holds it);
  - six record pickers (response document, public terms, lessons, requirements, plan, costing) that are empty on a fresh bid and that no screen can create;
  - a hand-typed requirements matrix (key, source record, response, how handled).
- **Duplication found:**
  - the four-role commercial approval (PM, PMO Lead, Finance, CEO) is the same chain Costing runs on the price;
  - the sources (requirements, plan, costing, public price) are what Costing builds (scope, estimates, costing, billing split);
  - the client's decision on the bid is recorded on both lines (Costing's Bid outcome station and RFP response's outcome).
  - What RFP response alone has is the client-facing bid response document, its review and submission pack. Nothing in the product produces the inputs for it, and it needs setup PSL has not made: a response template, a submission route, a publisher, an Engineering Lead reviewer, team inputs.
- **Hand-off:** Costing's Bid outcome station already records a bid sent outside the factory (AMG-RFP-2026-015) and a win hands on to the SOW and Engagement. RFP response's own win hands off to Engagement, but nothing on live has run it.
- **Dry run on a copy of live:** new bid logged, PM assigned, Costing started by itself as the PM and waited at Scope. A hand-started RFP response stopped at "A currently authorised source owner must reaffirm the response instruction" with no screen to fix it.
- **Proposal:** merge the pre-sale bid work into one line, Costing.
- **Decision (design engineer, PSL to confirm; reversible):** RFP response stays in Start work as a note, "This happens on the Costing line", and cannot be chosen. Process IDs, the `rfp-response/v1` definition, its API and any existing work are unchanged. Frontend only.
- **PSL to confirm:** does PSL want a Tola-composed bid response document and submission pack as its own step? If yes, PSL sets the response template, the submission route, the publisher and the Engineering Lead reviewer, and the line is rebuilt to start from the approved Costing price with nothing typed.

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

<!-- Lines 2, 5, 8, 9, 10 (design engineer) and 11–18 (backend engineer): add a section when you start the line. -->

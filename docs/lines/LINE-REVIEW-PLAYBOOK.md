# Line review playbook — how every PMO line is cleaned up

**For:** anyone (person or agent) taking a line in [LINE-STATUS.md](LINE-STATUS.md) from "Not checked yet" to "Ready to test".
**Why:** the PMO demo is on 9 Dec 2026. Every line must start where the work really starts and never ask for something the product already knows. The factory must run it to a verified result. The line is tested once, then we move on.
**Where this comes from:** the design engineer's live testing of Log a received bid, Costing and commercial submission, Engagement, Log an issue and Request a change (1–8 Dec 2026). Every rule below is a pattern we already applied there.

## The split

| Lines | Owner | Scope |
|---|---|---|
| 1–10 | Design engineer + her agent | Frontend and backend |
| 11–18 | Backend engineer + his agent | Frontend and backend |
| 19–26 (Finance, HR) | Deferred | Not touched before the demo |

Each owner updates **their own rows** in LINE-STATUS.md when they start a line and when they finish it.

## The method, for one line

Work through the steps in order. Write the answers to steps 1–3 in the line's section of [LINE-REVIEWS.md](LINE-REVIEWS.md) **before** you change code. They are the "why" the next person reads.

### 1. Where does it really start?

- What real event starts this work? A signed SOW, a meeting held, a Friday, an issue raised, a release ready.
- Who starts it? Use the [six roles](../../guide/11-FULL-PRODUCT.md#role-based-work-and-supervision). The PM does the project's work. The PMO Lead assigns and approves. CTO and CEO have their own scopes.
- **If it follows another line, does that line hand off automatically?** Engagement hands to Planning, for example. If yes, the person should not have to start it again by hand.
- Can it be started from Start work for the right roles, and does it appear there under a name the user recognises? "Controlled change and signed closure" was not recognisable as "Start a change".

### 2. What does it ask for, and do we already know it?

List **every** input the start form and each station asks for. For each one, ask:

- **Do we already have it?** Examples: the project, its reference, the client, the PM, the SOW, the scope modules, contacts, dates, the bid.
  - If yes, derive it or pre-fill it, and don't ask for it.
  - **One project has one reference.** No typed Reference anywhere except the bid intake.
  - IDs are automatic (ISS-001, CR-001).
- **Is it a choice from records we hold?** Then use a picker.
  - If the picker is empty, link to the place where one is made.
  - If there is only one possible choice, pre-select it.
- **Is it a date?** Use our DateField, never a browser date box.
- **Is it proof?** Proof is optional unless a rule says otherwise. Don't demand an unrelated record, such as a "policy decision" as proof of a client contact.
- **Does it ask for the same fact twice?** For example, the PMO Lead "confirms" a PM who is already assigned. Drop the second ask.

### 3. Is it duplicated somewhere else?

- Is the same thing recorded in two places? A drawer on a project tab plus a Start work line, or "Log X" plus "Start X".
  - **Merge them into one action** that records the thing and starts the factory at once.
  - The project tab becomes **a list** of what was recorded, with each item's stage, plus any links (for example the issue workbook).
- Two steps, "record then start"? Make it one.
- Two lines doing the same job for different inputs? Make it one line with a choice inside it, as with Request a change: add a module or change a module.

### 4. Will the factory run it end to end?

- Walk every station: agent work, then human decisions, then the verified output, then the downstream hand-off.
- For each human station, ask: who does it, and do they actually hold the permission and role on a real project?
  - Check this on live-shaped data, not just test fixtures. That's where Engagement failed.
- **Missing setup:**
  - If the rule is general, such as "the PMO Lead assigns the PM; the PM does the rest", it is **one company-wide rule**, not a per-project setup that new projects lack.
  - If a value is truly a PSL business decision (money, approvers, client terms), don't invent it. Hold that station with a plain message saying what's missing and who sets it, and record it as "PSL to confirm".
- **Client-facing steps.** Sending to the client is optional. If sending isn't set up, the PM records that it was sent and records the client's answer. This is the SOW pattern, D-233.
- **Rework.** "Asked for changes" goes back to the station that produces the thing, keeps history, and makes a new version for review. This is the SOW pattern, D-230.
- **Stale or age checks** must not stop work that has already been approved (the #282/#283 pattern).

### 4a. Does Tola suggest, and does the person approve? (design engineer rule, 9 Dec 2026)

PSL Factory is AI-assisted. Every human step should look like the Costing stations: **Tola drafts or suggests, and the person confirms or changes it.** For every human station, ask:

- Can Tola draft or pre-fill this from what the project already holds? That includes the scope, estimates, issues, actions, changes, the SOW, uploaded notes or transcripts, and earlier reports.
- If yes, show Tola's suggestion with a short "Why?" (the sources it used). The person confirms, edits or rejects it. Don't make them start from an empty form.
- Tola's suggestion is never the decision. Recording the decision stays with the person's role and its permissions.
- If a model isn't available, the person can still fill the form by hand, and the page says so in plain words.

### 5. Plain words and dead ends

- Refusals say what's wrong, why, and what to do next, in business words. No codes like `D11.engagement_assignment: MISSING`.
- One "your turn / not your turn" label per page, and it must be correct.
- No dead ends: every empty state or refusal links to the fix.

### 6. Check it against the boards

- The boards in `design/canvas/project` (LINE-*, STATION-*, SCR-*) are the spec.
- If a page has no board, follow the nearest line's pattern.

### 7. Prove it, then hand it over

1. **Automated test**, with real services and PostgreSQL. It starts the line the way Start work does, runs the factory worker after each step, records each human decision as the right role, and reaches the verified output and the downstream receipt. Include one rework path if the line has one.
2. **Live-shaped dry run.**
   1. Restore a copy of the live database: `pg_restore` a fresh `pg_dump` into a throwaway DB. Never write to the live DB.
   2. Drive the line through the API as the real staff users: start → every station → verified.
   3. Note every stop, fix it, and run again until it reaches verified.
3. **Screenshots**, desktop 1440 and phone 390, of the start form and each changed page.
4. Open a PR. Merge it when CI is green. Deploy.
5. Update [LINE-STATUS.md](LINE-STATUS.md):
   - Set the row to 🟢 **Ready to test**.
   - Say what changed, any PSL questions, and the PR number.
6. Record decisions in BUILD-DECISIONS.md, marked "design engineer decision, PSL to confirm" or "backend engineer decision, PSL to confirm".

## Company-wide rules already decided (design engineer, PSL to confirm)

- **Engagement:** the PMO Lead assigns the PM, and the PM does everything else on the project, including the project ID. A project with one named PM needs no PMO Lead step (D-236).
- **Changes:**
  - the project's PM decides changes on their own projects;
  - any PMO Lead decides changes on every project;
  - there is no CTO step and no separate Product or Engineering decider;
  - the PM or the PMO Lead can log a change, and everyone on the project sees who logged it.
- **RFP response** is removed from Start work. Bids go: Log a received bid → Costing → Engagement. The process ID stays.
- **Tola** may read meeting notes and other project sources to suggest decisions, actions and drafts. A person always confirms.
- **Client sending** is optional. Where sending isn't set up, the PM records that it was sent and records the client's answer (D-233).

## What you may decide without asking

**Decide, and record it** (it's reversible, and these patterns are already agreed):
- removing typed references and IDs;
- pre-filling known facts;
- merging duplicate entry points into one action;
- turning project tabs into lists;
- optional proof;
- the date component;
- plain refusals;
- dead-end links;
- automatic hand-off between lines;
- company-wide defaults for general role rules ("PMO Lead assigns, PM does the work");
- fixing factory stalls.

**Hold for the people and the morning** (ask, don't invent):
- money, prices and amounts;
- who approves what, beyond the six-role pattern;
- client-sending rules beyond the optional PM-record pattern;
- waivers;
- deleting history;
- anything that changes an approved board's layout in a way the patterns above don't cover.

## Questions to ask on every line (checklist)

- [ ] Where does this work really start, and does the previous line hand it off automatically?
- [ ] Who starts it, and can they see it in Start work under a name they recognise?
- [ ] For every field: do we already know it? Can it be derived, pre-filled or picked?
- [ ] Is there a typed reference, ID or project name? Remove it.
- [ ] Is it recorded anywhere else (project tab, another drawer, another line)? Merge it.
- [ ] Is it "record, then start"? Make it one action.
- [ ] Does every human station have a real person with the right role on a live-shaped project?
- [ ] Is any setup missing? Is it general (make it company-wide) or a PSL decision (hold it with a plain message)?
- [ ] Client-facing step: can the PM record the send and the answer if sending isn't set up?
- [ ] Does rework go back to the right station and keep history?
- [ ] Are refusals and empty states in plain words, with a link to the fix?
- [ ] Do the dates, pickers and layout match the design system and the boards?
- [ ] Did it run from start to verified on a copy of live? Is the row updated?

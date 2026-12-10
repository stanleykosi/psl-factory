# Where we are (5 Dec 2026, morning)

The goal: PSL runs a real project end to end on its own fresh PSL (`psl_fresh`, app on port 3002), starting with the bid **Bvndle App**. This page tracks what is live, what is running, what is decided but not built, and what waits on PSL.

## 1. Live on your PSL now
| What | Since |
|---|---|
| Costing rule set up and confirmed: rate card, price checks, in use | 4 Dec |
| A different rate for one role on one project (asked by PM, approved by Head of PMO) | 4 Dec (#236) |
| PMO Lead can log received bids; Bvndle and Anchoria are logged | 4 Dec (#240) |
| The organisation no longer appears as a project | 4 Dec (#240) |
| Admin can read rules; Who does what reviewed in place | 4 Dec (#241) |
| Tola: no project to pick, general or project answers, asks which project when unclear, reads bid documents, no false "sources changed" | 5 Dec (#242) |
| **Who does what fills itself from staff roles** (Kosisochukwu = PMO Lead + Head of PMO, Temisan = Finance) on every project | 5 Dec (#244) |
| Tab and segmented "ink fill" motion | 4 Dec (#237) |
| **Pre-sale decisions** in Setup (PMO Lead assigns bids; PM and PMO Lead record outcomes; use for every project) — waiting for you to save, review and put in force | 5 Dec (#243) |
| **Contingency in costing** (resources + operational costs + contingency, then margin; internal only) — needs PSL's % in Setup → Costing rule | 5 Dec (#247) |
| **Assign PM** lists the PMO team (Camala, Kosisochukwu); the assigned PM is named in Who does what and can work the bid; Unassigned shows bid names | 5 Dec (#248) |
| Assign PM asks no proof; assigning starts the PM's costing work (Anchoria started for Camala) | 5 Dec (#249) |
| **Costing approval: PM → PMO Lead → Finance → CEO** | 5 Dec (#250) |
| **Costing line** (Scope → Estimates → Costing → Price + split → Approvals → RFP response / SOW in PSL layout → client signs); SOW template loaded on Bvndle and Anchoria — PM name/email already on accounts | 5 Dec (#246) |
| The PMO Lead who assigned a bid sees its work in Waiting on others | 5 Dec (#251) |
| Templates organisation-wide (Admin + PMO Lead can open); PSL address fixed: 10B Admiralty Way, Lagos | 6 Dec (#252) |

## 2. Running right now
| Build | What it does | State |
|---|---|---|
| ~~Costing line + PSL SOW~~ (live 5 Dec, #246) | Costing line stations: Scope → Estimates → Costing → Price + billing split → Approval → (RFP: response, wait for won/lost) → SOW in PSL's layout → client signs. Direct proposals: the SOW is the proposal and the signature is the win | Being reworked to these decisions; sample PDF for your review |

Merge order: Finance chain → Contingency → Costing line + SOW (it sits on the other two).

## 3. Today's target
1. Pre-sale live → set the rule on your PSL → **Kosisochukwu assigns Camala to Bvndle**.
2. Finance chain and contingency live → you set PSL's contingency % in Setup → Costing rule; PMO Lead + Finance Lead confirm it.
3. Costing line + SOW: tests, your review of the sample SOW, then live (may run into tonight).
4. Then Camala works Bvndle through Scope → Estimates → Costing.

## 4. Decided, not built yet (don't lose these)
| # | Item | Source |
|---|---|---|
| 1 | Unassigned queue: show bids that are stuck, with the reason (not "nothing waiting") | 4 Dec |
| 2 | Any PM (not only the PMO Lead) can log a received bid by role; remove the `--allow-bids` stopgap | 4 Dec |
| 3 | Admins whose rights come from their role can't see Mark reviewed / Put in force on rule versions (one-line fix in the shared check) | Pre-sale build report |
| 4 | Recording a **lost** bid with a reason refuses a PMO Lead with role-only rights (database guard) | Pre-sale build report |
| 5 | ~~A plain PM still needs stored permissions to work a new bid as its PM~~ — done 5 Dec (#248) | Pre-sale build report |
| 6 | **Discounts**: PM records the client-agreed discount; below the 10% floor needs CEO approval; PSL's document says management can override/suggest discount % | 4 Dec + PSL doc |
| 7 | **Risks**: a place for the PM to record risks during the project | PSL doc |
| 8 | **Issue records** carry PSL's field list (reference, severity, owner, actions, escalation, resolution, dates) | PSL doc |
| 9 | Weekly client report generated from project data with role-based access — check against PSL's list (status, progress vs plan, deliverables, milestones, risks, client decisions, next steps) | PSL doc |
| 10 | Project registration captures client representative contact and tentative start date | PSL doc |
| 11 | Lost bid / declined proposal closes the project with a written reason | PSL doc (in the SOW build) |
| 12 | Write the step-by-step RFP-to-closure guide for PSL | 3 Dec plan |
| 13 | ~~Load PSL's SOW template; PSL's office address~~ (done 6 Dec) | SOW build |
| 14 | Tola's thinking states (#239) — needs your design sign-off | 4 Dec |

## 5. Waiting on PSL (or on you)
| # | Question |
|---|---|
| 1 | **Contingency %** to put in the costing rule |
| 2 | **Bid / no-bid**: does PSL decide whether to pursue a bid before working on it? If yes, who decides and on what |
| 3 | **Laptop request workflow** (HR → IT → Finance → Management) in PSL's document: in scope for this platform or not |
| 4 | **Jira**: PSL tracks tasks in Jira — connect it, or keep tasks in the platform |
| 5 | Engineering questions in PSL's document: which small jobs can reuse an existing approval; what Support records when it accepts or returns a handover |
| 6 | Templates PSL still has to supply: bid response, meeting notes and reports, release ticket, escalation and emergency forms |
| 7 | People: Dele (CEO), Uriel (HR Lead), Lawal (Finance) are invited but haven't joined; Frank (CTO) has no invitation yet |

## 6. Known test failures that were already on main
Closure and costing role-access tests, the served-schema version test, the record-permission report test, demo seed tests, preparation handoff, process navigation (pmo_head), RFP submission pack seed, and several weekly-reporting tests. None come from this week's changes (checked against main each time); they need a clean-up pass.

## Decisions log (this week)
- Roles decide who does what; Who does what is for exceptions only (4 Dec).
- PMs and the PMO Lead log received bids (4 Dec).
- Pre-sale: PMO Lead assigns bids; PM records outcomes; PMO Lead can act as PM (4 Dec).
- Tola: open conversations across your projects (4 Dec).
- Costing approval: PM → PMO Lead → Finance → CEO (5 Dec).
- Contingency in costing; SOW in PSL's layout (5 Dec).
- Scope and estimates are the first stations of the Costing line; the billing split is approved with the price (5 Dec).
- Two paths: formal RFP (response, then SOW after a win) and direct proposal (the SOW is the proposal) (5 Dec).

Full detail: `delivery/connect/NIGHT-LOG-4DEC.md`.

- Testing (5 Dec): each build runs only the tests near its change, on its own test database; no full 1,000-test runs. The old failing tests go to a clean-up pass.
- RFP path: the price is approved before the bid response goes out, and the response uses that approved price; SOW follows the win (5 Dec).
- Setup should be organisation-wide (6 Dec). Next small ones: Costing rule, Pre-sale decisions. Needs decisions: Delegation, Who does what. Admin may replace templates (6 Dec, #253).

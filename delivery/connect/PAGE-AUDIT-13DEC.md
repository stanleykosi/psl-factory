# Page audit: the pages that are not yet on the line design (13 Dec 2026)

Read-only audit. No code was changed. Source: `frontend/src/app` (37 `page.tsx` files) and `frontend/src/features`. Design language read from `design/canvas/pm-lines/STATIONS-SPEC.md` and the LINE and STATION boards in `design/canvas/project/`.

## What the lines have that the other pages lack

- One station at a time: numbered station row on top, each station Done / Your turn / Waiting, clickable to step back.
- Tola's work is already filled in; the person edits in place (steppers, chips, inline text, Why? with a quoted source).
- A running summary panel, one clear confirm button with a line saying what gets recorded, a Reference tab.
- Plain words, no technical IDs, sample-data tag and a state chip (YOUR TURN, WAITING, DONE).
- Fonts: Archivo headings, IBM Plex Sans body, IBM Plex Mono for references only.

The other pages mostly use the older SCR-xx look: a page title with an eyebrow, `Panel` cards, `dl` rows, and a table with tabs. Their CSS uses tokens (no stray hex), so restyling is mostly structure, not colour clean-up.

## Findings that cut across pages

1. **Duplicate lists.** `/exceptions` and `/verified` are the same lists as the Exceptions and Verified tabs in My work (`QUEUES` in `features/my-work/model.ts`). Nothing in the app links to them.
2. **Orphan pages.** No in-app link was found to `/finance/payments`, `/finance/month-end`, `/verified`, `/exceptions`, `/notifications` page (the bell opens a drawer) or `/clients` from the main bar. The top bar has only My work, Projects, Overview, Assistant, Setup (`shell/destinations.ts`). Finance has no home.
3. **Placeholder pages.** Four of the seven Setup tabs say "X comes next. This part of Setup arrives in a later release." (`features/setup/ReservedTab.tsx`): Roles, Costing rule, Payroll visibility, Staff accounts. Roles is the one `/setup` should open on; today `/setup` redirects to Rules.
4. **v7 and mock leftovers.** `features/decide-v7/` is only re-exported by `features/decide/*` shim files (format, presentation, useDecision, DecisionContent, DecideStates). `app/work/[id]/(item)/layout.tsx` keeps a second, older frame for non-numeric work ids ("a v7 item"). `features/workspace/` is the engine behind every line and `features/floor/` is the 3D floor used only by Overview. `app/frame-fixtures` is a test fixture.
5. **Technical text shown to people.** Work page crumb prints `Work {id} · {reference}` (`work-item/live/LiveWorkItemView.tsx`). Decision page prints "checksum ab12cd34" and per-source hashes (`decide/LiveContent.tsx`, `shortHash`). Error cards print "Reference {code} for support" (Overview). Delivery tab shows a mono reference per line. Project journey shows each work item's `reference` in mono.
6. **Cards where a table belongs.** Notifications (rows with when / what / work / state), Finance rules (Panel per group), project Journey (an `ol` of work items), Delivery tab (an `ol` of six lines), Retrospective saved versions (a `ul`), Client detail "Projects" and "Project contacts" panels, Setup rules "Next" panel. Phone card variants of existing tables are fine.
7. **Empty states without guidance.** "No projects you can see yet. You see projects your roles cover." and "No lines to show yet." say nothing about what to do. Setup placeholders give no date or owner.
8. **Panels silently dropped.** `PanelView` in the live work page leaves out any panel key with no adapter, so a non-line work item can render as a near-empty page.

## Summary table

| # | Route | Renders | For | Verdict | Board in design/canvas |
|---|---|---|---|---|---|
| 1 | `/assistant` | `assistant/AssistantHome` | everyone with Assistant | keep-and-restyle | `project/SCR-05-desktop*.dc.html`, `AGENT-concepts` |
| 2 | `/assistant/[conversationId]` | `assistant/ThreadPage` | same | keep-and-restyle | `project/SCR-05-desktop-thread.dc.html` |
| 3 | `/clients` | `clients/ClientsList` | PMs, leads, finance | keep-and-restyle | `project/SCR-35-desktop.dc.html` |
| 4 | `/clients/[clientId]` | `clients/ClientDetail` | same | convert-to-table | `project/SCR-35-desktop-detail.dc.html` |
| 5 | `/exceptions` | `exceptions/ExceptionsList` | leads, PMO | merge-into My work (Exceptions tab) | `project/SCR-10-desktop.dc.html` |
| 6 | `/verified` | `verified/VerifiedList` | everyone | merge-into My work (Verified tab) | `project/SCR-14-desktop.dc.html` |
| 7 | `/finance/payments` | `finance/payments/PaymentsView` | Finance | keep-and-restyle | `finance/project/SCR-20-desktop.dc.html`, `SCR-32` |
| 8 | `/finance/month-end` | `finance/month-end/MonthEndView` | Finance | keep-and-restyle | `finance/project/SCR-36-desktop.dc.html` |
| 9 | `/frame-fixtures/phone-back` | `PhoneBackFixture` | developers | remove (dev/test only) | none |
| 10 | `/my-work` | `my-work/MyWork` | everyone | keep-and-restyle | `project/SCR-01-*`, `MYWORK-queue-concepts` |
| 11 | `/notifications` | `alerts/NotificationsPage` | everyone | convert-to-table | `project/SCR-15-desktop.dc.html` |
| 12 | `/overview` | `overview/OverviewPage`, `floor/*` | CEO, CTO, leads | redesign-from-scratch | `project/SCR-06-desktop.dc.html` (old), `LINES-desktop` |
| 13 | `/` | `shell/HomeRedirect` | everyone | keep (redirect only) | n/a |
| 14 | `/projects` | `projects/ProjectsPage`, `ProjectsList` | PMs, leads | keep-and-restyle | `project/SCR-22-desktop.dc.html` |
| 15 | `/projects/[caseId]` (Journey) | `projects/ProjectJourney` | PM, leads | redesign-from-scratch | `project/SCR-07-desktop.dc.html`, `J04-desktop`, `LINES-desktop` |
| 16 | `/projects/[caseId]/delivery` | `projects/DeliveryTab` | PM, PMO | convert-to-table | `project/SCR-43-desktop.dc.html`, `DELIVERY-flow-desktop` |
| 17 | `/projects/[caseId]/milestones` | `projects/MilestonesTab` | PM, finance | keep-and-restyle | `project/SCR-38-desktop*.dc.html` |
| 18 | `/projects/[caseId]/documents` | `projects/DocumentsTab` | PM | keep-and-restyle | `project/SCR-08-desktop.dc.html` (for the review page) |
| 19 | `/projects/[caseId]/money` | `projects/MoneyTab` | finance, CEO | keep-and-restyle | none (SCR-27 costing is related) |
| 20 | `/projects/[caseId]/registers` | `projects/RegistersTab` | PM, PMO | keep-and-restyle | `project/SCR-11-desktop*.dc.html` |
| 21 | `/projects/[caseId]/actions` | `projects/ActionsTab` | PM | keep-and-restyle | `project/SCR-29-desktop.dc.html` |
| 22 | `/projects/[caseId]/documents/[documentId]` | `documents/DocumentReview` | reviewers | redesign-from-scratch | `project/SCR-08-desktop*.dc.html` |
| 23 | `/projects/[caseId]/milestones/complete` | `projects/MilestoneComplete` | PM | redesign-from-scratch (as a station) | `project/SCR-19-desktop.dc.html` |
| 24 | `/projects/[caseId]/retrospective` | `retrospective/RetrospectiveView` | PM, PMO | redesign-from-scratch (as a station) | `project/SCR-33-desktop.dc.html` |
| 25 | `/settings/alerts` | `alerts/AlertSettingsPage` | everyone | keep-and-restyle | `project/SCR-15-desktop-settings/-email/-whatsapp/-account` |
| 26 | `/setup` | redirect to `/setup/rules` | admins | keep, but point at Roles once built | `project/SCR-13-desktop.dc.html` |
| 27 | `/setup/roles` | `setup/ReservedTab` | admins | redesign-from-scratch (empty today) | `project/SCR-13-desktop*.dc.html` |
| 28 | `/setup/rules` | `setup/RulesView` | admins, CEO | keep-and-restyle | `project/SCR-13-desktop-rules.dc.html` |
| 29 | `/setup/rules/delivery` | `setup/DeliveryRulesView` | admins | merge-into Rules | `project/SCR-13-desktop-delivery-rules.dc.html` |
| 30 | `/setup/rules/finance` | `setup/FinanceRulesView` | admins, finance | merge-into Rules, convert-to-table | `project/SCR-13-desktop-finance-rules.dc.html` |
| 31 | `/setup/costing-rule` | `setup/ReservedTab` | CEO, PMO | redesign-from-scratch (empty today) | `project/SCR-39-desktop*.dc.html`, `SETUP-costing-*`, `GUIDE-2-COSTING-RULE.md` |
| 32 | `/setup/delegation` | `setup/DelegationView` | leads, CEO | keep-and-restyle | `project/SCR-13-desktop-delegation.dc.html` |
| 33 | `/setup/payroll-visibility` | `setup/ReservedTab` | CEO, finance | redesign-from-scratch (empty today) | none found (closest `SCR-13-desktop-permission`) |
| 34 | `/setup/staff` | `setup/ReservedTab` | admins | redesign-from-scratch (empty today) | `project/SCR-21-desktop*.dc.html` |
| 35 | `/setup/templates` | `setup/TemplatesView` | admins | keep-and-restyle | `project/SCR-34-desktop.dc.html` |
| 36 | `/sign-in` | `sign-in/SignInView` | everyone | keep-and-restyle | `project/SCR-17-desktop*.dc.html` |
| 37 | `/staff/join` | `join/JoinView` | invited staff | keep-and-restyle | `project/SCR-17-desktop-setup.dc.html` |
| 38 | `/work/[id]` and `/work/[id]/history` | `work-item/*`, `work-item/live/*` | everyone | keep-and-restyle (host for lines) | `project/SCR-02-desktop*.dc.html` |
| 39 | `/work/[id]/decide` | `decide/DecideView`, `decide-v7` shims | approvers, finance | redesign-from-scratch (as an approve station) | `project/SCR-03-desktop*.dc.html`, `STATION-f-approve-desktop` |
| 40 | `/work/[id]/outcome` | `rfp/OutcomeView` | PM | merge-into Bid line (bid outcome station) | `project/STATION-f-bidoutcome-desktop`, `SCR-16-desktop-rfp-outcome*` |
| 41 | `/work/[id]/respond` | `response/ResponseView` | PM | merge-into Bid / SOW stations (client signs) | `project/SCR-16-desktop*.dc.html`, `STATION-f-clientsigns-desktop` |

Rows group the 37 route files: the six project tabs share one `[tab]/page.tsx` (rows 16-21), the work page and History share a layout (row 38), and the Setup tabs and rule sub-pages are listed one per row.

Counts by verdict (41 rows):
- keep-and-restyle: 19 (rows 1, 2, 3, 7, 8, 10, 14, 17, 18, 19, 20, 21, 25, 28, 32, 35, 36, 37, 38)
- redesign-from-scratch: 10 (12, 15, 22, 23, 24, 27, 31, 33, 34, 39)
- merge-into: 6 (5, 6, 29, 30, 40, 41; row 30 also needs a table)
- convert-to-table: 3 (4, 11, 16)
- keep as-is, redirects: 2 (13, 26)
- remove: 1 (9)

## Per-page notes

**1-2. Assistant (home and thread).** A chat with conversation list on the left, thread in the middle, agent panel on the right. Uses its own `assistant.css`, mascot images and "TalkTo" picker, none of which appear on the lines. The line boards treat Tola as the worker inside a station ("Tola is working", "Why?"), but here Tola is a chat. The thread shows "Started · INV-0415" references. Empty state for no agents says "Ask a Lead or Admin to check your access". Keep the chat, restyle it to the line look, and have drafted work open as a station. Boards exist (SCR-05 set and AGENT-concepts) but predate the stations.

**3. Clients list.** Already a table (CLIENT, PROJECTS, BILLING CONTACT, STATE). Oddity: one table mixes client groups and single-project rows, so "Projects: 1" appears beside a client name that is really a project title. Split into clients with an expandable projects column. Not in the top bar (hangs under Projects). Board SCR-35.

**4. Client detail.** Panels for Billing contact, Projects, Owed, contact history as a bullet list. "Projects", "Project contacts" and contact history are repeated-field records and should be tables. Board SCR-35-desktop-detail.

**5-6. Exceptions and Verified.** Both are table pages that repeat My work tabs. Same `WorkListRow` data, same filters. Fold them into My work (add a coverage line there) and delete the routes, or make them the tab URLs. Exceptions text "Your own exceptions also appear in My work, marked Fix" shows the duplication. Boards SCR-10, SCR-14.

**7. Finance payments.** Table with INVOICE, WORK, INVOICED, RECEIVED, STILL OWED, STATE, OVERDUE BY plus phone cards: the right shape. Own `payments.css`, mono invoice link, "You can't open this page" empty state with no next step. No link from the app; Finance has no entry in the top bar. Restyle with the Finance line look (`finance/project/LINE-finance-*` boards) and give Finance a home.

**8. Finance month-end.** Table of month-end tasks (TASK, WHERE IT IS, STATE) with an eyebrow "FINANCE / MONTH-END" and agent avatar. Closest to a line already; make the tasks real stations. Board SCR-36. Reached only by URL.

**9. Frame fixture.** `/frame-fixtures/phone-back` returns 404 unless `FRAME_FIXTURES=1`. Dev only. Move it under the test folder.

**10. My work.** The hub: tabs (Needs me, Waiting on others, Started by me, Active, Decisions, Exceptions, Unassigned, Verified), filters, table plus phone cards, 15 s polling. 8 tabs is a lot. It is a work list, so keep the table but give each row a station chip (which station it is at) the way the lines do, and cut the tab count (merge Decisions into Needs me; Verified and Exceptions stay). Boards SCR-01 plus MYWORK-queue-concepts.

**11. Notifications.** A grouped list ("Needs you", "For information") of alert rows with a "New" tag. Rows have the same fields every time (when, what, project/work, state): convert to a table with a clear unread marker. Bell drawer (`AlertsDrawer`) duplicates it; keep one. Board SCR-15.

**12. Overview ("Factory floor").** A flat list of lines with square station counters, an optional 3D floor (`Floor3D`, WebGL), four totals, every line tagged "Not available yet", and a link to All exceptions. This is the v7 factory-floor idea. It looks nothing like the lines, the 3D view is a toy, and every line tag is a placeholder. Redesign as a leadership dashboard: one table of lines (open, waiting on a person, stopped, verified this month) with station bars matching the station row, linking to My work filtered by line. Remove `floor/` once replaced. Board SCR-06 is the old floor; `LINES-desktop` is nearer.

**13. Home.** Redirect only.

**14. Projects list.** Table (PROJECT, PM, WHERE IT IS, NEEDS A PERSON, STOPPED) with Active / Closed / All tabs and phone cards. Right shape. Empty state "No projects you can see yet" gives no next action. Restyle only. Board SCR-22.

**15. Project journey.** Four fact tiles, then "The whole journey, oldest first": a list of work items (line name, reference in mono, started/updated dates, grey state tag), plus a side panel that is just a link "Ask me about this project". This is the page that should show the line stations at a glance: for each line, which station it is at and who owns it, as a table with the station row. The grey "neutral" tag for every state hides what needs a person. Redesign. Boards SCR-07, J04, LINES-desktop.

**16. Delivery tab.** Numbered list of six delivery lines with a mono reference, state tag and "Updated" date, plus a closure waits-on list. Same fields per row: make it a table with a station progress column. Boards SCR-43, DELIVERY-flow-desktop, and the `LINE-delivery-*-desktop` boards.

**17-21. Milestones, Documents, Money, Registers, Actions tabs.** All already tables with phone cards, and they share `project-tabs.css`. Money has a "where this figure comes from" side panel that shows source detail; Registers prints the issue title in a mono column. Light restyle only: align headers, row heights and tags with the lines. Documents tab is thin (4 columns). Boards: SCR-38, SCR-11, SCR-29; none for Money or Documents tab.

**22. Document review.** Sections drawn as cards with an Audience panel and Blockers, and review controls. Technical: audience and blockers read like policy output. Rebuild as a review station (see STATION-f-sowreview-desktop): what was drafted, what changed, Approve or Return with a note. Board SCR-08.

**23. Milestone complete.** A form page with a Milestone panel, radio group and checkboxes, then a "Milestone recorded" card and "What happens next". PMO completes milestones, so this is a line in all but name. Make it a station with the evidence checklist pre-filled and one confirm button. Board SCR-19.

**24. Retrospective.** Saved versions as a bullet list, a long form, a checklist strip and an action form. Retrospective is a station of the emergency fix and closure lines (board `LINE-pmo-emergency-stations` has one), so the standalone page duplicates it. Redesign as a station; show saved versions as a table. Board SCR-33.

**25. Alert settings.** Channel switches (email, WhatsApp) and a "recent alerts sent" receipt list. Small and fine. Restyle only. Boards SCR-15-*-settings, -email, -whatsapp, -account.

**26-27, 31, 33-34. Setup placeholders.** Roles, Costing rule, Payroll visibility and Staff accounts each show the same "comes next" empty block. These are the "rubbish pages" the design engineer will hit. All four have boards (Roles SCR-13, Costing rule SCR-39 and SETUP-costing-*, Staff SCR-21, Payroll visibility none). Either build them or hide the tabs until they exist; today the tab bar promises seven things and delivers three.

**28-30. Setup rules (Rules, Delivery rules, Finance rules).** Rules is a table (RULE, AREA, CURRENT VALUE, VERSION) with a "Set a rule" panel. Delivery rules and Finance rules are sub-routes with their own page titles; Finance rules uses a Panel per group instead of a table. Show "VERSION" and "Save as version N" in plain words ("last changed by X on date") rather than a version counter. Fold both sub-routes into Rules as filters or sections, one table. Boards SCR-13-desktop-rules, -delivery-rules, -finance-rules.

**32. Delegation.** Table (FROM, TO, DATES, REASON, STATE) with an "Add a delegation" panel or drawer. Right shape. Restyle only. Board SCR-13-desktop-delegation.

**35. Templates.** Table (DOCUMENT, USED BY LINE, STATUS, Action) with upload. "Version 3 · DOCX" and "test template" badges are developer-flavoured. Restyle. Board SCR-34.

**36-37. Sign in and Join.** Two-column brand screen. Fine; restyle fonts and buttons to match the app. Join is by invitation only; error copy intentionally says little. Boards SCR-17-*.

**38. Work item (overview and history).** The host page for every line (the lines draw their stations inside it). For work with no line station it shows the older panels: agent panel, state panel, facts strip, `dl` rows, tasks, a reconcile panel. The crumb prints `Work {id} · reference`; History is a table (WHEN, WHAT HAPPENED, VERSION) and the version column is technical. A second frame remains for non-numeric (v7) ids. Keep, remove the v7 frame and the id in the crumb, show a plain "No station for this work yet" instead of dropping panels. Boards SCR-02 (many states).

**39. Decide.** One decision screen: Amount, To, Version with "checksum", Sources with hashes, then a Your decision panel (Approve, Return, Reject with a note). Used for invoice release. Same job as the lines' approval stations, but laid out as a `dl`. The shim files `decide/format.ts`, `presentation.ts`, `useDecision.ts`, `DecisionContent.tsx`, `DecideStates.tsx` point into `decide-v7`: move the code in and delete the folder. Redesign as the approve station (what was decided, what changed, Approve or Return with a note). Hide the checksum behind Reference. Boards SCR-03 plus STATION-f-approve.

**40. Outcome.** Old "Record the outcome" form (won, lost, pending) with an aside. The Bid line now has a bid-outcome station; keep one. Verify the Bid line links here before deleting. Boards: STATION-f-bidoutcome, SCR-16-desktop-rfp-outcome*.

**41. Respond.** "Record a response" form (who responded, which version, when, note, a genuine-confirmation checkbox) with team-input and signature variants and a reconcile panel. Client signatures now have a station (STATION-f-clientsigns). Merge the form into those stations; keep the reconcile panel as a recovery state. Boards SCR-16 set.

## Redesign batches (most seen first)

1. **My work and the work page host.** My work (10), Work item and History (38), Notifications and the bell drawer (11), Exceptions and Verified folded in (5, 6). Everyone sees these every day; these set how every line feels around the stations.
2. **Assistant.** Home and thread (1, 2). Second most used; make drafts hand off into stations.
3. **Project pages and tabs.** Projects list (14), Journey (15), Delivery (16), Milestones, Documents, Money, Registers, Actions (17-21), Document review (22), Milestone complete (23), Retrospective (24), Clients and client detail (3, 4).
4. **Decisions and responses.** Decide (39), Outcome (40), Respond (41). Approvers use these; they should look like the approve and client-signs stations already drawn.
5. **Overview.** One leadership page (12). Own batch because it needs new data shape (station per line) and the 3D floor is removed.
6. **Finance pages.** Payments (7) and Month-end (8), plus a Finance entry in the nav. Needs the `LINE-finance-*` look.
7. **Setup and settings.** Build or hide the four placeholder tabs (27, 31, 33, 34); fold Delivery and Finance rules into Rules (28-30); restyle Delegation and Templates (32, 35); Alert settings (25).
8. **Sign-in and join.** Restyle (36, 37). Small, last.
9. **Remove.** Frame fixture (9); `features/decide-v7` once decide is rebuilt; the v7 work-item frame; `features/floor` once Overview is rebuilt; `ReservedTab` once Setup tabs exist.

## Gaps in the boards

- No board for Money tab, Documents tab, Payroll visibility, or a Finance home.
- Boards SCR-01 to SCR-49 (all dated before the lines redesign of 9-10 Dec) show the old page style. They are the right content but need redrawing in the station look for batches 1-5 above.

## Correction (13 Dec, checked after the audit)
`/exceptions` is linked inside the app (frontend/src/features/work-item/WorkItemOverview.tsx and ExceptionsList.tsx), so "no in-app link" is wrong for it. It still duplicates the Exceptions tab in My work. Links to `/verified` and the Finance pages were not re-checked.

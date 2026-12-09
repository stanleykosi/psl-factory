# Night log — 4 December 2026

## Morning summary (read this first)

**Everything below is merged into `main` and live on your PSL at http://localhost:3002.**

| What | PR | Where on screen |
|---|---|---|
| Invitations you send can be accepted (database fix) | #231 | — |
| Setup works for you as admin; your company settings open on PSL | #231 | Setup |
| Invited people table, status, *Get a new link* | #231 | Setup → Staff accounts |
| PSL's costing rule: rate card, Finance examples, two confirmations, use for PSL | #230 | Setup → Costing rule |
| Department leads read rules (read-only); Finance Lead enters examples | #230 | — |
| One person can hold two decision roles (From/Until dates) | #232 | Setup → Who does what |
| Team leads invite their own members | #233 | Setup → Your team (for leads) |
| Client discount on proposals; below the 10% floor needs the CEO's own approval | #234 | Proposal page (after costing) |

**Your next steps:** Kosisochukwu and Temisan (and Bayo, Frank, Dele) open their links → Who does what (PMO Lead,
Finance) and switch it on in Rules → Costing rule (guide: `GUIDE-2-COSTING-RULE.md`) → first RFP.

**Decisions to glance at:** items 6 (two-role dates default to one year), 11 (read-only rules in the database),
24 (below floor = cheaper than cost × 1.10, shown as "% over cost"), 25 (billing stages stay entered by Finance).
**My mistakes, caught and fixed:** items 9 and 16.

**Not done yet:** a different rate for one role on one project (decided, not built); walking every screen in a
browser (I checked them through the server and tests, not by clicking).

---

You said at bedtime: follow my recommendations on any decision, keep track of every decision, keep the work going.
Each decision below says what I chose, why, and how to undo it. Newest at the bottom.

## Where things stood at bedtime

- Fresh, real PSL organisation running at http://localhost:3002 (database `psl_fresh`). You are its administrator.
- Teams created: Administration (you), PMO, Finance, HR. Invited and not yet joined: Kosisochukwu Alimba (PMO Lead),
  Temisan Agbeyegbe (Finance Lead).
- The demo (`psl_demo6`) is stopped and untouched.
- Merged today: #227 invites and Roles, #228 organisation start and organisation-wide rules, #229 Who does what.
- Open: the admin-access branch (`fix/setup-admin-access`, no PR yet) and #230 costing rule.

## Decisions

1. **Invitations sent by the Administration lead can be accepted.** A database safety check only accepted an invitation
   when the sender held a per-workspace grant; you work through your team role, so Kosisochukwu's and Temisan's links
   would have failed when they opened them. The check now also accepts the active lead of the organisation's
   Administration team on that workspace; every other condition is unchanged. *Undo:* reverse migration
   `identity.0022_admin_lead_invitations`.
2. **Department leads read the organisation's rules in Setup, read-only** (your decision this evening). PMO Lead and
   Finance Lead get `policy.read`; never configure or activate.
3. **The Finance Lead enters the costing price-check examples** (`costing.oracle.capture`), consistent with your
   3 December decision that Finance does the price check.
4. **The costing rule names PSL's real decision roles** ("PMO Lead", "Head of PMO", "Finance"), not only one-word roles.
5. **Applied tonight to your PSL:** the invitation fix (decision 1) is on `psl_fresh` (migration 0022 applied, backend
   restarted). Checked on a throwaway copy of your PSL: an invitation from you was accepted; the copy was deleted.
   Kosisochukwu's and Temisan's existing links should now work.
6. **One person can hold two decision roles** (e.g. PMO Lead and Head of PMO): Who does what will ask for a "From" and
   "Until" date for the combined roles, defaulting to today and one year ahead. The platform itself requires an end
   date for combined roles (so they get reviewed again); I chose one year as the default. *Change:* any dates you like
   when you save.
7. **PR #231 opened** (admin access, invited-people table, invitation fix). I will merge it when its tests and CI pass,
   as you asked ("merge whatever needs to be merged").
8. **PR #232 opened: one person, two decision roles.** Who does what now allows e.g. PMO Lead and Head of PMO for one
   person, with From/Until dates (default today to one year ahead, editable), and shows existing combined roles with
   their end date. Small server change: the appointments list now includes each combined role's dates. 21 server
   tests and 53 screen tests pass. Merge order tonight: #231, then #230 (costing), then #232.
9. **Caught and corrected my own mistake in decision 1.** The first version of the invitation fix was rebuilt from an
   older copy of the database check and silently removed "team leads may invite their own members" (added on
   21 November, migration 0019). The wider tests caught it before anything merged. The corrected fix builds on the
   current check and also covers leads inviting their members when the Administration lead stands behind them.
   Your PSL database has the first version applied; I am re-applying the corrected one there (reverse to the 0019
   state, then forward) once its tests pass. Nothing you did is affected: the only person who joined is you.
10. **Corrected invitation fix applied to your PSL** and checked again on a throwaway copy (an invitation from you was
    accepted; copy deleted). Backend restarted. PR #231 is merging when CI passes.
11. **Read-only rules reach the database too.** The database keeps its own list of what a Finance Lead's role may do.
    I added "read rules" to it (migration workflows 0113) to match your read-only decision; "change rules" and "switch
    rules on" stay excluded, and a test now checks that. A safety test that forbade any rule-related action on that
    list now allows exactly "read rules" and still forbids the rest. *Undo:* reverse migration 0113.
12. **Costing rule (#230) merging** when CI passes; then it goes on your PSL with migration 0113.
13. **Costing rule merged (#230) and live on your PSL** (Setup → Costing rule). Guide part 2 written:
    `delivery/connect/GUIDE-2-COSTING-RULE.md`.
14. **Disk clean-up:** free space had dropped to 4.9 GB. I removed 23 old helper checkouts whose work is already
    merged and that had no unsaved changes (their branches stay in git). Free space is now 19 GB. Kept: the demo,
    the fresh PSL, design files, launch film, and one unmerged branch (be-hr-readers).
15. **Started: team leads invite their own members** (e.g. Kosisochukwu invites PMs), with their team's pending
    invitations and "Get a new link". Builder running.
16. **My mistake: #232 (two roles per person) merged although its last test run reported 1 failure.** My merge script
    waited for the tests but did not stop on a failure. CI passed. I am finding the failing test on main now and will
    fix it in a follow-up PR; from here on the merge scripts stop on any test failure. The two-roles change is not yet
    put on your PSL until this is resolved.
17. **The #232 test failure was an outdated test, not a bug.** It expected a PMO Lead to be refused from Who does what;
    since your read-only decision (merged with #230), leads can read it. Updated the test to check what you decided:
    a lead can read the page but cannot draft or change it. Small follow-up PR after its run.
18. **Leads invite their own members: PR #233.** A team lead gets Setup → "Your team": their members, waiting
    invitations with status and "Get a new link", and "Invite a team member" (name, sign-in name, email → join link).
    I sent it back once: the first version showed a non-admin lead only "Your team", which would have hidden Costing
    rule from Kosisochukwu and Temisan; leads also see Rules, Who does what and Costing rule (read-only where it is
    not theirs to change).
19. **Checked on a throwaway copy of your PSL:** a PMO Lead who joins through your invitation can open Rules, Costing
    rule and Who does what (read-only; no buttons to change them). Copy deleted.
20. **#233 (leads invite their members) merges only if all its tests and CI pass** — the merge script now refuses on
    any test failure. The outdated appointments test fix (item 17) is folded into #233 instead of a separate PR.
21. **Merged and live on your PSL:** #233 leads invite their own members (Setup → "Your team"), and #232 one person
    with two decision roles. All setup screens checked after the update. All 31 tests and CI passed for #233.
    Invitations waiting on your PSL: Temisan, Kosisochukwu, Bayo Uriel, Frank Sola, Dele Momodu.
22. **Started: discounts** (your decision of 4 Dec): the PM records a client-agreed discount on the proposal; below
    PSL's 10% floor it needs the CEO's explicit approval. Building on a branch; not merged without passing tests.
23. **Discount PR #234 built** (150 tests pass): PM records the client-agreed discount (percent or amount, reason, the
    client's request as proof) on the proposal; below the floor the proposal is held until the CEO separately approves;
    the SOW states the agreed price; billing is held if stage amounts don't add up to the discounted total.
24. **Decision: how "below floor" is judged.** PSL's spreadsheet sets prices as a markup on cost (cost × 1.20 / 1.15 /
    1.10) but its SOW health check divides by price; mixing them made PSL's own baseline price read "Below baseline".
    I chose to judge a discounted price against the rule's own prices: below floor = cheaper than cost × 1.10, shown as
    "x% over cost". Example: 10% off ₦20,790,000 = ₦18,711,000 = 8.0% over cost → Below floor → CEO approval needed.
    (I told you "about 7.4%" earlier; that was margin on price — 8.0% over cost is the consistent figure.)
    *Change:* if PSL prefers margin on price, it's one setting in the discount code.
25. **Billing stages stay entered by Finance** (a discount holds invoicing until the stages add up to the discounted
    total). Working stages out automatically needs PSL's split per project — you said it varies — so not invented.
26. **Discount merged (#234) and live on your PSL** (migration pmo 0087 applied, backend restarted). It appears on a
    project's proposal once there is a costing calculation — so you'll see it when the first RFP reaches costing.

## 4 Dec daytime (user awake)

27. **Per-project rate built and live (#236, pmo 0088, API 1.42.0).** The PM asks for a different monthly rate for one
    role on one project (reason + proof); the project's Head of PMO approves, or the CEO when the Head of PMO asked.
    The costing recalculates; fixed once the SOW is signed. Applied to psl_fresh.
28. **Admin proof upload fixed (#235).** The rate card's PDF upload answered 404 for the admin (organisation workspace
    reached through a staff role). Live.
29. **User decision: roles decide who does what.** PMO Lead = Head of PMO (one role), Finance Lead = Finance, CEO, CTO;
    Who does what only for exceptions. Built on branch `roles-from-staff`, NOT merged: 6 new test failures (four
    database-side approval checks still read only Who does what; PMO Lead who is PM on a project must not become its
    Head of PMO; the assign-PM queue). 12 other failures also fail on main.
30. **Stopgap (user: "Yes, stopgap"):** Kosisochukwu named PMO Lead and Temisan Finance in Who does what so they can
    confirm the costing rule today; remove once roles-from-staff is live.
31. **User decision (4 Dec evening): auto-filled Who does what.** The platform keeps Who does what (D05) filled from staff
    roles — PMO Lead → PMO Lead + Head of PMO, Finance Lead → Finance, HR lead → HR, CEO, CTO; PMs from Assign PM — so
    every existing approval check (including database guards) works unchanged. Who does what is for exceptions only.
    Replaces branch `roles-from-staff` (abandoned). Build running in branch `roles-auto-fill`.
32. **Kosisochukwu can log received bids** (start_organisation `--allow-bids`, run on psl_fresh). Logging failed with
    "stale revision" — fixed (create_case refreshes the project version after organisation rules are copied). The
    organisation home no longer shows in Projects. PR pending.
33. **Main was broken by direct pushes** (eaa6526f..981a54bc, 9 lint errors + money-guard). User: "fix the lint errors
    and merge" → #238 merged; tab fill #237 merged. AI thinking states in #239 (awaiting design sign-off).
34. **Bvndle App bid logged** (REF-555-34); waiting for PM assignment — needs a PM who has joined, and Who does what on
    the project (resolved by item 31).
35. **User decision (4 Dec evening): pre-sale decisions.** PMO Lead assigns received bids to a PM; the PM records the
    bid outcome and the PMO Lead may too; the PMO Lead may stand in as PM on any project (assign themselves). PSL's
    independence rule still applies: where the PMO Lead is the PM, someone else takes the Head of PMO step. A Setup
    screen for these (organisation-wide, copied into projects, apply to existing) is being built in `presale-decisions`.
    PSL people: Kosisochukwu = PMO Lead, Camala Chelsea = PM (joined), Temisan = Finance Lead, Dele = CEO, Uriel = HR,
    Frank = CTO (not invited yet), lawal = Finance member.

36. **5 Dec 02:05 WAT — Assistant fixes live (#242).** User asked: no project to pick in a new conversation; general vs project questions answered accordingly; Tola asks which project when unclear; stop showing "sources changed" after a real answer. Built, 21 targeted backend tests + 145 frontend tests + CI green, merged. Live: backup `psl-factory-backups/psl_fresh-2026-12-05-pre-242.dump`, live worktrees moved to main 7b3a842c, 8 migrations applied (pmo 0088–0093, workflows 0114–0115), backend/app/worker restarted. Also found the Tola worker was started without the uploads settings, so it could not read bid documents; `.claude/launch.json` fresh-worker now loads uploads.env.

37. **5 Dec 07:05 WAT — Roles auto-fill live (#244).** Who does what fills from staff roles. Regression: 2105 tests, failure set identical to main. Merged; CI then showed one frontend mock missing `from_staff` (my merge raced a CI watcher that dropped on a network error; lesson: confirm the run conclusion, not the watcher exit). Fix PR #245. Live: backup `psl_fresh-2026-12-05-pre-244.dump`, worktrees at 349dd762, `sync_staff_roles --tenant psl` (dry run then real): Anchoria and Bvndle got D05 (Kosisochukwu PMO Lead + Head of PMO, Temisan Finance); home already in line. Restarted.

38. **5 Dec (user decision):** commercial costing approval becomes PM → PMO Lead → Finance → CEO. Read PSL's PMO operations document from the PM (SharePoint): SOW comes after a won bid; costing needs contingency; discounts need management approval; lost bids close with a reason; SOW must follow PSL's Scope of Work template (not yet: generic sections, no template loaded on psl_fresh). Builder started for the Finance step.

39. **5 Dec (user decisions):** contingency in costing and a PSL-layout SOW approved (builders started). Scope and estimates merged into the Costing line as its first stations; billing split entered with the price and approved in the PM → PMO Lead → Finance → CEO chain; the SOW is drafted after a win from those stations. SOW builder redirected accordingly.
40. **5 Dec (user):** Costing line supports both paths — formal RFP (response, outcome, then SOW) and direct proposal (SOW is the proposal; signature = win). SOW builder told.

41. 5 Dec 12:50 — Pre-sale decisions merged (#243, 4313cbfc) after its own 37 tests passed on the combined code and CI passed on 4848142. psl_fresh backed up (pre-243.dump), migrated (agents 0024 from main), app restarted, API 1.50.0. The full 1,013-test run took 3.8 h and its 27 failures were in areas pre-sale doesn't touch; from now on, targeted runs only, each lane on its own test database (two lanes were colliding on test_psl).

42. 5 Dec — Design engineer: on the formal RFP path, approve the price first; the bid response uses the approved price and scope; the SOW follows the win. Sent to the SOW build (#246). Contingency (#247) merging after its checks on the combined code.

43. 5 Dec 13:55 — Contingency merged (#247, 73b0ef68; 43 tests OK on combined code, CI success on 87852b0a). Backup pre-247.dump; live restarted; API 1.51.0.

44. 5 Dec 16:10 — Assign PM fix merged (#248, 1858e3f4; 39 tests OK on combined code; CI success on a8e9fa46 after rewording 'PMO staff'). Backup pre-248.dump; live restarted; API 1.52.0. Live check: Bvndle and Anchoria offer Camala Chelsea and Kosisochukwu Alimba.

45. 5 Dec 17:25 — Assign PM: no proof, assignment starts the costing work (#249, dbe13888; CI success; 21+66 targeted tests). Backup pre-249.dump. Ran start_assigned_bid_work --tenant psl --apply: Anchoria's costing work started for Camala. Live restarted; API 1.54.0. Gap noted: assigner sees it in Active, not Waiting on others.

46. 5 Dec 17:50 — Finance chain merged (#250, 90149200; 91 tests OK on combined code; CI success on 096cda40). Backup pre-250.dump; workflows 0116 applied on psl_fresh; live restarted; API 1.55.0.

47. 5 Dec 22:05 — Design engineer approved the sample SOW: Costing line + SOW merged (#246, 69064a9b; 7 modules OK on combined code; CI success on 5d03978a). Backup pre-246.dump; pmo 0094 applied; load_psl_sow_template --apply loaded it on Bvndle and Anchoria; reportlab 5.1.0 (pinned in requirements.deploy.txt) installed in the local venv for the SOW PDF; live restarted; API 1.57.0.

48. 5 Dec 22:20 — Waiting on others for the assigner merged (#251, a6bb031a; 40 tests OK on combined code; same 2 role-scoped failures as main; CI success on 20215e31). Backup pre-251.dump; live restarted. All of today's builds are live.

49. 5 Dec — Design engineer: PSL address fixed (10B Admiralty Way, Lagos), no input; Templates organisation-wide (Admin got 'no access' on it); all of Setup should be organisation-wide (inventory first). Camala's name and email already on her account. Builder started (fix/org-templates-address).

50. 6 Dec 00:45 — Org-wide Templates + fixed address merged (#252, 6453df2f; 54 tests OK on combined code with main 9d891ee6; CI success on 4fbc123f; API 1.59.0). Backup pre-252.dump; agents 0025 applied (from main); ran record_organisation_address --apply (10B Admiralty Way, Lagos) and load_psl_sow_template --apply (home loaded; projects already had it); live restarted.

51. 6 Dec — Design engineer: the Admin may replace templates. #253 merged (bd731a3f; 20 targeted tests OK; CI success on 5a4cd9fa); code-only, backend restarted.

52. 6 Dec — Costing rule + Pre-sale decisions organisation-wide merged (#254, 1b1aedc5; 73 tests OK; CI success on cea7033c). Backup pre-254.dump; live restarted.

53. 6 Dec — Card spacing (16px desktop / 12px phone) on work item pages, design engineer signed off on screenshots: #255 merged (8f084b13; CI success); app restarted.

54. 6 Dec — Scope fix merged (#256, 884548cb); put_bid_work_on_psl_line --apply moved Anchoria (Camala) and Bvndle (Gato Honey) onto PSL's line. Found: no OPS.factory_*_execution profiles on real PSL (home or projects) -> every line stuck 'Execution rules need review'. Design engineer approved organisation-wide execution settings, PM (by role) as resolver, governed coordinator, engineering-default limits. Builder started (feat/org-execution-settings). Loading-skeleton builder also running (design/load-all-at-once).

55. 6 Dec — Page-ready skeleton (work item + project pages) signed off on screenshots: #257 merged (605604fa; CI success); backend, worker and app restarted (also picks up #256 in the running backend). ~20 other pages listed for the same treatment.

56. 6 Dec — One skeleton per page + header gap + ~25 pages: #259 merged (b64ff2d8; CI success on 61716a5f, which already contained main 24507423). Backup pre-259.dump; restarted. Backend dev (stanleykosi, 98b41ba7) merged 'Price PSL work from resource and operational costs without a required contingency': PSL asked to drop the mandatory contingency, following the workbook. The unconfirmed 10% rule version (entered 5 Dec) still carries 10% if confirmed; a new card without contingency is needed if PSL wants none.

57. 6 Dec — Design engineer: keep the 10% contingency (resource cost base) on PSL's rate card. Checked after 98b41ba7: the 5 Dec version still computes contingency and can still be confirmed; contingency is optional, not removed. Next: Temisan enters price-check examples with the 10% figures, Kosisochukwu + Temisan confirm, Admin uses it for the organisation.

58. 6 Dec — Costing rule 2 (10% contingency) confirmed (PMO Lead 13:29, Finance 13:44) and in use for the organisation (scope source 3). Found: Anchoria and Bvndle pinned the old 4 Dec source -> P14-Q01 INVALID ('Choose a current reviewed studio calculator source'). Builder started (fix/projects-follow-costing-rule): unpriced projects follow the new org rule; priced ones keep theirs.

59. 6 Dec — Execution settings merged (#258, b54b4033; 10 new tests + 246/253 targeted, 7 known env/pre-existing; CI success on 19870bfd). Backup pre-258.dump. apply_execution_settings --tenant psl --apply: 27 settings on home, Anchoria, Bvndle. Work 1 (Anchoria) and 2 (Bvndle) now resolve their profile: governed coordinator, resolver Camala / Gato. Live restarted. Open: per-line role table and default limits need PSL confirmation (D-218); escalation people still per project.

60. 6 Dec — Merged #260 (projects follow the org costing rule; 31 tests OK; CI success on 2466586c) and #261 (PM reads own bid so Tola can draft scope; 36 tests OK; CI success on 26f77462). Backup pre-260.dump. follow_organisation_costing_rule --apply: Anchoria + Bvndle now on rule v2 (10% contingency), resolve ACTIVE. Incident: demo-live/frontend/node_modules was emptied ~18:16 (likely npm ci/clean through a worktree symlink); fresh-app could not start. Reinstalling with npm ci under heavy-lock. Rule for builders: never write into a symlinked node_modules.

61. 6 Dec — Costing page around PSL stations (+ More menu on every work page) signed off on screenshots: #262 merged (1921803a; 34 combined tests OK; CI success on 6989c836); restarted. Worktree cleanup rule: remove a symlinked node_modules link BEFORE git worktree remove, never --force with the link present.

62. 6 Dec — Made a fictional test RFP for practice: demo-files/test-rfp-harbourline-fleet-tracking.pdf (Harbourline Fleet Tracker, HFF-RFP-2026-014, deadline 21 Dec 2026 17:00 WAT). Explained costing board (13 Nov, 7 steps) vs built stations (4–5 Dec decisions); design engineer: don't update the board now. Found the PMO Lead SOW review exists in the flow but isn't its own station; asked the line-stations builder to split it out. Replace-bid-document builder running.

63. 6 Dec — Design concepts published to the main canvas (version 1796588192-e3c0): STATION-page-concepts (A focus card + rail, B conversation-first, C sheet, D side-by-side; desktop + phone, Harbourline Estimates) and SETUP-costing-rule-simple (daily rates, 20/15/10, 10% contingency, sample check fixed to cost × (1 + margin)). Merged with page-saved canvas.json (kept 4 SCR-07 boards). Waiting for the design engineer's pick.

64. 6 Dec — New Estimates station (Tola proposes people × days per role with a reason; edit and confirm; no proof uploads; empty running cost blocks confirm): #265 merged (088e4ab7; 31 + 29 tests; CI success on e18d2bd1). Backup pre-265.dump; live restarted. Open: confirm 'a week = 5 working days' for the indicative length; station-page concept choice pending.

65. 6 Dec — Design engineer: first station concepts too scattered; asked for new references and 3–4 concepts, each on its own board, keeping today's block station bar. New refs REF-23..42; concepts E Guided steps, F Live receipt, G Plan board, H Review by exception, each its own page (desktop + phone), published (canvas version 1796592778-1c49). CON-SP-A..D marked rejected. Line stations (#263) approved; builder merging main before I merge.

66. 6 Dec — Design engineer chose CON-SP-F Live receipt for the station page.

67. 7 Dec — Line stations merged (#263, 459798b1; CI success on 029bcd7f); backup pre-263; restarted. Live receipt (F) drawn for Scope, Price & split, Approvals (Finance), SOW review (PMO Lead) and Setup costing rule; published (canvas 1796600547-dc47). Replace-bid PR #264 conflicts with main; to resolve.

68. 7 Dec — Replace the bid document merged (#264, 84ee31a5; 74 tests OK; CI success on ec667e81); backup pre-264; restarted. Design: More is an icon; no button text wraps; white divider between neighbouring done stations; Download PDF on SOW review; add-a-line options board (recommend 4).

69. 7 Dec — Design engineer: draw the missing costing stations (Costing, Bid outcome, SOW, Client signs), put costing on one page, and design every line's stations on its own page (station types A–E); build each line as its design is confirmed, starting with costing, while other lines are designed. Two designers running (costing page; station types + line pages in 3 batches).

70. 7 Dec — Published costing line page (line-costing, 9 stations + setup) and station types + 16 line pages (PMO + delivery). Main canvas now at 40 pages (the max). Finance/HR line pages going to the Finance canvas.

71. 7 Dec — All line station pages published: 16 on the main canvas (regenerated, full station lists) + 8 Finance/HR on the Finance canvas (version 1796605346-98c0). Waiting for the design engineer to confirm costing, then each line.

72. 7 Dec — Design engineer confirmed the costing line design ("Yes, start building"). Two builders started from main 84ee31a5: (a) costing station pages in Live receipt, all nine stations (feat/costing-live-receipt, Sonnet, API 1.70.0 if needed); (b) Setup → Costing rule with daily rates per role, PMO Lead + Finance confirm with no uploads, monthly cards migrated to the same daily rates (feat/costing-rule-daily-rates, Opus — money rule, API 1.71.0). Other lines wait for the design engineer's confirmation, page by page.

73. 7 Dec — Costing pages PR #266: rounds 2 (desktop to boards, reference drawer, nine blocks) and 3 (phone: one-line rows, sticky bar) pushed; Estimates phone 11px overflow being fixed. Costing rule PR #267 (daily rates, PMO Lead + Finance confirm, no uploads, API 1.71.0): CI green on 9af09b55; 153 backend tests (5 own-expectation slips fixed and re-run OK); no data rewrite — monthly cards read as the same daily rates. Open for the design engineer: who may change the rule (built: Administration only; board shows Finance editing), who presses Use for PSL, sign-off on both PRs. After #267 merges, #266 rebases to read rate_unit (day).

74. 7 Dec — Design engineer: PMO Lead and Finance may change the Costing rule values. Sent to #267 with two engineering proposals for PSL to confirm: the editor may give their own role's confirmation (two different people still confirm), and either confirmer may press Use for PSL.

75. 7 Dec — Costing station pages merged (#266, 12151f84; CI success on d13c77fd after fixing client-response, token and focus tests). Frontend only; live app (3002) moved to main and restarted. #267 builder: PMO Lead and Finance edit the rule (CI success on 0cb72d80); now merging main, taking API 1.70.0, and making the costing pages read rate_unit (day) with a 5-working-day week labelled as an assumption. I merge on green CI, then back up and restart the backend.

76. 7 Dec — Costing rule merged (#267, e7fa80b0; CI success on d88af20d; 57 backend + 78 frontend tests on the final head). Squash title says API 1.71.0 but the served version is 1.70.0 (checked). Backup pre-267.dump; no migrations; fresh + demo-live at main, backend, worker and app restarted. Live: PMO Lead and Finance edit daily rates; two different people confirm; either confirmer presses Use for PSL; station pages read rates per day; indicative length assumes a 5-day week. For PSL to confirm: the 5-day week, the two-people rule, who presses Use for PSL. Worktrees costing-pages and costing-rule removed.

77. 7 Dec — Design engineer: RFP response line next. Builder started (feat/rfp-live-receipt from main e7fa80b0, Sonnet): nine stations in Live receipt, reusing the costing layout, outside proof only on Record the outcome; must reach green CI before reporting; API 1.71.0 only if a read is missing.

78. 7 Dec — Design engineer tested costing live: not following the boards. Issues: Why? shows on the right not under the row; running costs scattered; no thousands separators in amount boxes; where milestone payment % goes; still many cards per station; waiting text after Confirm; Costing says only "waiting". Diagnosed: on Anchoria (work 3) estimates confirmed and the rule is configured, but the calculation (ACT08) never ran. RFP builder stopped. Opus fix builder started (fix/costing-pages-to-boards) on all points plus the stuck calculation; it compares every page with the boards before reporting; I check again before showing.

79. 7 Dec — Costing fixes merged (#268, dff63f64; CI success on 6b6cb1a9; 95 backend + 105 frontend tests). Root cause of "Costing waits": bid-started costing inputs named no plan/engineering/security estimate, so the calculation never ran; confirming the estimate now links it as those (D-226, proposal). Pages: Why? under its row, aligned running-cost strip, thousands separators in ₦ boxes, milestones → billing stages at Price & split, no extra cards, no waiting text after Confirm, current station orange (no pale blue). Backup pre-268; live moved to main and restarted; ran link_psl_estimate_sources --work 3 --apply (Harbourline Fleet Tracker, estimate 2 by Gato Honey) → commercial inputs 102, work ready. Open for PSL: after calculation, the proposal on a received bid needs the requirements and a SOW source — does the bid document count as the requirements?

80. 7 Dec — Harbourline (work 3) cost calculated (CostingRun 1) after the fix. Design engineer: the received bid document counts as the requirements. Builder started (fix/bid-as-requirements): link the bid as requirements at estimate confirmation, find what SOW source the proposal needs, extend the live command; I run it on work 3 after merge.

81. 7 Dec — Estimates rows merged (#269, 3a7082b3; CI success on a0bd1f4d): each role once (picker excludes used roles), plain blue × removes a role, each milestone billed once, receipt fits its content and stays in view. Frontend only; live app (dev server) on main. Requirements builder (bid as requirements) still testing, uncommitted.

82. 7 Dec — Live bug: admin's unconfirmed rule draft (CostingRule 3) makes costing.configured raise PolicyHold "Choose a current reviewed studio calculator source", so work 3 shows role keys (snake_case), Unknown costs, Costing waiting. Design engineer: the rule in use must keep applying until the new version is confirmed and put in use. Opus fix builder started (fix/rule-in-use-while-draft from main 59c8e14e). Note: main has 59c8e14e "Use shared workbook chooser and rate table" (not from this session).

83. 7 Dec — Bid as requirements merged (#270, b44d4f94; CI success on 6414a1f2 after one re-run of a flaky recovery.test.tsx; 27 + 82 backend tests). Confirmed scope pinned as the sow source (D-227, no business rule). Not deployed yet: the backend goes live together with the rule-draft fix, then I run link_psl_estimate_sources --work 3 --apply (after a backup).

84. 7 Dec — Rule-draft fix merged (#271, 808ab7c3; CI success on f48d1e06; 37 + 57 backend tests; new test fails on old code). Cause: costing.superseded treated an admin's unconfirmed daily draft as replacing a pre-7-Dec named-owner rule in use; also priced projects would have lost their version after Use. Backup pre-271; live at main (includes #270 and 01041b81); work 3 reads role names again from rule 2; ran link_psl_estimate_sources --work 3 --apply → commercial inputs 114 (bid as requirements, scope as sow source); waiting for the proposal. Gap noted by builder: factory_commercial may list a rule-owner review for a kept priced project after a new version is in use.

85. 7 Dec — Harbourline (work 3) had stopped at "owner_needed" at 11:23, before #271 went live at 13:21 (the rule check failed on the old code). Rule check passes now (rule 2 + price check 2). Backup pre-resume-w3; resumed with factory.manage 'resume' (execution actor honey, the PM), then ran work_factory --work 3 --until-wait. Costing calculated again, proposal made (CommercialRevision 1). Work 3 now waits for the PM to propose the billing split (stages adding to 100%). Note: the background worker only picks up work with a recorded background request, so a resume alone does not move it; product follow-up worth considering.

86. 7 Dec — PM project count merged (#272, 8af62e00; CI success on ebfe0286; 7 + 29 backend, 119 frontend tests). Assign PM dropdown shows a quiet grey number beside each PM (open bids + projects they are accountable for, each counted once; no number if unreadable, never 0). Backup pre-272; live at main, API 1.72.0. Gaps: no test for lost/closed exclusion; a PMO Lead named only through a lead-mode staff record may be undercounted on the project side.

87. 7 Dec — Design engineer: work 4 (AMG-RFP-2026-015) Costing showed "Not yet" for contingency, total and the three prices although the rule is set. Cause: bid assignment (rfp_assignment_queue) starts the commercial work without a background progress request, so the worker never runs it (work 4 had none; work 3 was 'held'). Backup pre-run-w4; ran work_factory --work 4 --until-wait: team 3,880,000 + running 860,000 + contingency 388,000 = 5,128,000; standard 6,153,600, baseline 5,897,200, floor 5,640,800 (rule 3, now in use). Proposal made; waits at Price & billing split. Fix builder started (fix/bid-costing-runs-itself).

88. 7 Dec — Design engineer: bring back daily-rate editing on Setup → Costing rule (live page had become workbook-only after 7a6f4d91, another developer), keep the workbook upload as a top button. Four concepts drawn (canvas 1796650284-36e7); design engineer chose B "Check before use": upload opens a side panel comparing now vs workbook, "Use these rates" puts them in use (PSL's 7 Dec rule: upload goes straight into use, no second confirmer). Builder started (feat/costing-rule-upload-check).

89. 7 Dec — Design engineer decision: Finance is the only approver of costing rule hand edits (PMO Lead confirmation removed; replaces #267's two-person confirm). If Finance edits, one button "Confirm and approve" saves, approves and puts it in use. If the PMO Lead edits, Finance presses "Approve and use" once. Upload unchanged (concept B). Sent to the concept B builder, same PR. PSL to confirm (open item: Finance can change rates alone).

90. 7 Dec — Bid costing runs by itself merged (#273, 5a700b4c; CI success on 6467be76; 26 + 1 backend tests, new test fails on old code). Assigning a bid now requests background progress as the PM; confirming scope, estimates or linking sources wakes the work. Backup pre-273; live at main. Works 3 and 4 were already moved by hand (both at Price & billing split), so no backfill. Note: costing runs after milestones are recorded (existing station order); a 'held' progress row is not woken.

91. 7 Dec — Design engineer: after the CEO approved work 4, the page showed "Write a note first." and still the CEO's turn, no success toast. Server: all four approvals recorded (PM, PMO Lead, Finance, CEO); split 1 recorded (UAT 20 / Kick Off 50 / Go Live 30). Front-end causes suspected: success notice ignored, note demanded for Approve and shown before any press, stale panel after the press, approvals page shows "Not proposed" though the SOW read has the split. Fix builder started (fix/approval-after-press).

92. 7 Dec — Design engineer findings on work 4: (1) old cards and skeletons before stations load (What is to be signed, Client's response, Proof files) — remove everywhere; (2) wrong current station while loading; (3) viewed-station tile shows a blue outline instead of the board's marker; (4) scope rows' source chips overflow under the receipt — remove or move into Why?; (5) Price & billing split must let the PM choose Standard / Baseline / Floor as on the board; (6) Bid outcome needs Won/Lost, date, award letter, lost reason as on the board; (7) work page station count/current station not the 9-station line. Opus fidelity builder started (fix/stations-to-boards-2), 3 builders now running (rule-upload, approve-fix, stations-2).

93. 7 Dec — Approvals fix merged (#274, e79d720a; CI success on 1b57ed4b; 85 + 8 frontend tests, 4 of 6 new fail on old code). Toast after a decision; "Write a note first." only after a press (server requires a note for every verdict, note_required in apps/pmo/commercial.py); every panel re-reads after a press; billing split says "Not read yet" until the SOW read arrives. Frontend only; live app on main (dev server reloads). Root causes 3 and 4 inferred, to confirm live. Copy gap: the receipt still says "Return and Refuse need your reason" though Approve needs a note too.

94. 7 Dec — Costing rule concept B + Finance-only approval merged (#275, 989f0c99; CI success on ba8542a1; ~80 backend, 72 frontend tests). Inline daily-rate editing restored; Upload workbook button opens "Check the workbook" (read-only check endpoint, stores nothing); "Use these rates" goes straight into use (PSL 7 Dec). Finance alone approves hand edits (D-229, design engineer decision, PSL to confirm): Finance editor presses "Confirm and approve" once; others' drafts get "Approve and use". Backup pre-275; live at main, API 1.73.0; costing rule reads 200 for PMO Lead and Finance. Gaps: no Changed markers for uploads made before this change; rules saved under #267 can't be confirmed by the old two-person route — a new edit makes a fresh draft.

95. 7 Dec — Stations to the boards round 2 merged (#276, d50add88; CI success on c3934486; backend RFP/SOW tests ~110, frontend 300/300). Loading shows only the station layout (no old cards, neutral bar); viewed tile gets a white inner border; scope sources moved into Why?; price choice Standard/Baseline/Floor; Bid outcome Won (date + award letter) / Lost (reason) recorded on the costing line even without an RFP response (migration pmo.0095_rfp_direct_outcome, RFPOutcome.submission optional); My work shows "Station N of 9". Backup pre-276; migrated; live API 1.74.0; work 4 at Bid outcome, PM can record. Gaps: Lost also needs the client's message as PDF (server proof rule, not on board); disabled reason red under the button (board: amber note); phone Bid outcome is one card; other lines' My work rows still "of 5"; fidelity tool not run (no Playwright Chromium).

96. 7 Dec — Bid outcome gaps merged (#277, dc29fd5b; CI success on a051442d; backend 129/134 with 5 errors from missing pptx module in test_factory_reporting, frontend psl-stations/psl-sow/drift/focus suites pass). Direct Lost on the costing line needs only a reason (migration pmo.0096_rfp_direct_lost_needs_no_file; Won still needs date + award letter; a bid with a recorded submission still needs date + file for Lost). Disabled reason is an amber note above Record outcome; phone has the board's separate cards; empty Won note saves "Recorded as won. No note was added." but shows nothing; My work counts each line's own stations (23 lines; process-handoff shows no count). Screenshots checked against STATION-f-bidoutcome boards. Backup pre-277; migrated; live API 1.75.0; backend and worker restarted; outcome-gaps worktree removed. Not on the board: picking Lost hides the "If won" card. New tests not run against the old code.

97. 7 Dec — Work 4 stalled after the PM saved the SOW overview: it had no background progress row (run by hand earlier, before #273). Backup pre-sow-w4; ran `work_factory --work 4 --until-wait` → SOW done, now at SOW review (waiting for the PMO Lead); added its progress row. Works 1 and 2 (ready) also lack progress rows — left alone, user not working them. SOW panel label fix merged (#278, 23815e91; CI success on aacd149d; psl-sow + psl-stations 44/44): receipt says "PM checks · saved" once the overview is saved and the button reads "Save changes to the overview"; "your turn" only before the first save. Frontend only, live via hot reload.

98. 7 Dec — SOW review + Client signs to the boards merged (#279, f1394402; CI success on 32d9c878; backend 45 + 15 tests, frontend psl-stations 30 and 9 more suites). SOW review shows the 12 SOW sections openable read only (shared SowSections.tsx), Approve for the client / Return with notes, Prepared by line; Refuse hidden (server still allows). Client signs: Signed / Asked for changes / Declined, signer's name, title (new optional client_title, no migration), date, signed SOW upload; uses the existing commercial-response witness record. Backup pre-279; live API 1.76.0; backend and worker restarted. Open for PSL: what Asked for changes does after recording (nothing reopens the SOW yet); signed response alone doesn't move to Engagement and Planning (signature records + baseline still manual in the drawer); approve with no note sends a fixed line; Record signature sends the "came from the named client" confirmation as true (board has no tick).

99. 8 Dec — Design engineer decision: Client signs keeps the board's layout with no "came from the named client" tick. Pressing Record signature is the PM's confirmation (their name and the time are recorded). No change to #279.

100. 8 Dec — Laptop restarted overnight: the builder for Asked for changes stopped after opening PR #280 (CI green) and before its final report; PG16 (55433) and the live servers were down. Restarted PG16 and fresh-backend/worker/app. Renumbered the decision D-228 → D-230 (D-228 already used). Re-ran tests.test_psl_sow + test_commercial_client_response + test_factory_api: 62 OK (includes the full round trip: changes asked → back to SOW → Tola redraft → new version → fresh PMO Lead review → signed). Old-code failure not re-checked. Merged #280 (345f040a; CI success on 44292479). Backup pre-280; no migration; live API 1.77.0; backend and worker restarted; worktree removed. Costing line closed for the PM meeting. Not decided: limit on change rounds; whether changes may reopen scope/estimates/price (today only the overview).

101. 8 Dec — SOW sending made optional (D-233, design engineer decision, PSL to confirm) merged (#281, e8b29df5; CI backend + checks + GitGuardian pass on d0ace929). Merged main into the branch first (BUILD-DECISIONS conflict with the Support-issues entry, both kept); 88 backend tests OK on the merged code (test_psl_sow, test_commercial_client_response, test_factory_api, test_factory_commercial, test_contract_support); builder confirmed the main new test fails on old code. Client signs step 1 "Send the SOW to the client" (PM records sent to/how/where/date/proof, prefilled from the bid), step 2 locked until sent; factory waits for the PM instead of blocking on missing D11; Setup → Sending to the client is read-only. Backup pre-281; migrations pmo.0097, workflows.0119/0120 (plus main's policy.0035, workflows.0117/0118 from the other developer's Phase 0–2 work); live API 1.78.0. Work 4: next step "Record that the SOW was sent to the client." for the PM, can_record True. New finding: work 4's factory now blocked on "Required source evidence is stale: requirements" (the requirements record is older than the line's max_age_seconds execution setting); the staleness check applies at every step, even after approval. Left: Setup editor for D11; drawer's response form doesn't list PM sent records.

102. 8 Dec — Evidence age limit no longer stops an approved Costing line. #282 (991678e6; CI pass on 98eb91da): factory_commercial.approved_inputs(work); the "Required source evidence is stale" check applies only until the proposal's four approvals; 72 tests OK; new test fails on old code. Live check showed a second rule in factory.py marking the work blocked when any record is stale even on a person wait (a blocked work isn't woken by the PM's send) → #283 (e46b8311; CI pass on e2be1dca): approved commercial works keep person waits as waits; 87 tests OK; test fails on old code ('blocked' != 'waiting'). Backups pre-282, pre-resume-w4, pre-283; deployed; backend and worker restarted. Work 4 resumed: waiting for the PM to record the SOW send; its progress row was 'held' (known gap: held rows aren't woken) → re-enabled to queued with set_progress.

103. 8 Dec — Empty Issue/Change pickers link to where one is made (#284, 9febbcb6). Line status table created: delivery/connect/LINE-STATUS.md. New rule from the design engineer: a line goes to her only after the factory has been shown to run it end to end; all builders told.

104. 8 Dec — Engagement starts from a Costing win with no typed Reference (#285, cb13a3ff; CI backend + checks + GitGuardian pass on 392ffcfc; API 1.80.0, D-235). Backed up (psl_fresh-2026-12-08-pre-285.dump), deployed both checkouts, no migrations, backend and worker restarted. Dry run on a throwaway copy (psl_check) stopped at: missing D11 engagement rules (technical refusal shown), register details asked one at a time, contact proof must be a policy decision, and the final verify blocked by the psl_engagement_factory_guard trigger. Sent back to the Engagement builder (round 2, branch fix/engagement-live-run).

105. 8 Dec — Design engineer decision (PSL to confirm): the PMO Lead confirms the PM and the PM registers the project ID. Backed up (psl_fresh-2026-12-08-pre-engagement-rules.dump) and activated on AMG as psl-setup with a policy_decision record citing the decision: D11.engagement_assignment (213, ['PMO Lead']) and D11.project_identifiers (214, ['PM'], namespace psl:project-id, ascii, max 40). Request a change builder started (feat/request-a-change).

106. 8 Dec — Design engineer decision (PSL to confirm): the engagement roles are one company-wide rule (the PMO Lead assigns the PM; the PM does everything else, including the project ID). No second confirmation: a project that already has a PM skips "Record the PM assignment"; only a project with no PM asks the PMO Lead to assign one. The PM enters the details and the ID in one form. Sent to the Engagement builder (round 2).

107. 8 Dec (night) — Split agreed with the backend engineer: design engineer lines 1–10, backend engineer lines 11–18, Finance/HR (19–26) deferred until after the 9 Dec demo. Wrote docs/lines/LINE-REVIEW-PLAYBOOK.md, LINE-STATUS.md (owners) and LINE-REVIEWS.md on main (PR #286); the records-repo LINE-STATUS.md now points there. Freed disk (5.9 GB): dropped 31 unused scratch test databases (test_*, *scratch*, psl_verify1, psl_demo6_used_1150); live and demo DBs untouched.

OVERNIGHT PLAN (lines 1–10), at most 3 builders at once:
- Running: 4 Engagement (round 2), 6 Log an issue, 7 Request a change.
- Queue, in order, as lanes free: 2 RFP response, 8 Minutes, 10 Weekly client report, 9 Escalation, 5 Planning (after 4 merges).
- Each builder follows the playbook: review first (written into LINE-REVIEWS.md), fix, test, dry run on a copy of live to verified, PR. I review screenshots against the boards, merge on green CI, back up, deploy, set the row to 🟢 Ready to test.
- Held for the morning: any money, approver or client-terms value; anything beyond the agreed patterns.

108. 9 Dec 00:00 — #286 (playbook, shared line table) merged (4176acfd). Engagement round 2 merged: #287 (ebb7035e; CI backend + checks + GitGuardian pass on d12982a2; API 1.81.0; D-236). It adds a company-wide role rule (PMO Lead assigns, PM does the rest), records the PM automatically from the project's single PM appointment, and uses one form for details and the project ID. It also fixes the final-check guard (migrations pmo 0099, workflows 0121/0122). The builder's replay on a copy of live reached verified plus the Planning hand-off. Backed up (psl_fresh-2026-12-09-pre-287.dump), deployed, migrated, backend and worker restarted. Line 4 is ready to test (the row is updated in line 2's PR).
    Note for the morning: the Engagement builder left its own test runner (/tmp/runall.sh, PID 48224, idle) running. Its attempt to stop it was refused by the auto-mode check, so I left it rather than override that.
109. 9 Dec 00:05 — Line 2 (RFP response) builder started (branch fix/line-02-rfp-response). Lanes: 2, 6, 7.

110. 9 Dec 00:15 — Line 2 (RFP response) reviewed (PR #289, frontend only, held). The line repeats Costing's price chain, scope and client decision, and no screen can fill its inputs. Its proposal (D-237) shows it in Start work as "This happens on the Costing line" rather than a choice. HELD for the design engineer: it retires a line, which is a product decision. PSL question: do they want a Tola-written bid response document as its own step? Docs PR #290 sets row 2 "⛔ Your decision" and row 4 "🟢 Ready to test".
111. 9 Dec 00:20 — Request a change (PR #288) came back. It passed with test users only and conflicts with main (API 1.81.0, D-236 and pmo 0099 are already taken by #287). Sent back: rebase, renumber, and a dry run on a copy of live as the real users. Line 8 (Minutes) builder started. Lanes: 6, 7, 8.

112. 9 Dec 01:00 — Line 8 (Minutes) review on a copy of live (PR #291, docs only so far). Stops found:
    - live has no minutes template;
    - the PM lacks action.manage, so she can't confirm actions;
    - there's no confirm form in the app;
    - client minutes can't be sent and have no PM-records-send step;
    - the draft shows "reference #12" instead of names.
    Sent back to build all of these under the playbook's decide list. HELD for PSL: may Tola read meeting notes to suggest decisions and actions? The template falls back to a labelled demo template if PSL's isn't in the repo.

113. 9 Dec 01:30 — Line 6 (Log an issue + one reference per project) PR #292 opened (API 1.82.0, pmo 0100, D-237).
    - Dry run on a copy of live: AMG, logged as chealsea, issue ISS-002 reached verified.
    - Safety flag ("sensitive-source provenance"): the builder states it read no .runtime, .env or credential files and used mocks only for Graph. I scanned the diff: no secrets. The copy-of-live databases (psl_check_l06, psl_check) are dropped.
    - Sent back for three things: plain ISS-001 numbers (it had used AMG-RFP-2026-015-ISS-002), 7 lint warnings that failed frontend CI, and the missing screenshots.
    - PSL to confirm: only chealsea holds issue.own on AMG, so an owner other than the PM needs that grant.

114. 9 Dec 01:30 — Line 8 (Minutes) built (PR #291, 5e5c00fa). On a copy of live, both internal and client minutes reached verified, including one PMO Lead return.
    - What changed: the PM can confirm actions (company-wide PM right); MTG-001 and ACT-001 numbers are automatic; there's a confirm form in the app; the PM records the send and the client answer; the draft shows names; rework keeps history.
    - Demo minutes template, labelled "PSL to replace". Held: Tola reading notes.
    - The confirm form screenshot fits the design system.
    - Numbering clash fixed by assigning each open PR its own numbers, in merge order: #291 (1.82.0, D-237, pmo 0100), then #292 (1.83.0, D-238, pmo 0101), then #288 (1.84.0, D-239, pmo 0102). Line 10 (Weekly report) builder started with 1.85.0 and D-240. Lanes: 6, 7, 10.

115. 9 Dec 01:45 — Minutes (#291) merged (80995af9; CI pass on 5e5c00fa). Backed up (psl_fresh-2026-12-09-pre-291.dump), deployed both checkouts (a GitHub DNS blip on the first try, retried), migrated pmo 0100 and workflows 0123, backend and worker restarted. Line 8 is ready to test.
116. 9 Dec 01:45 — Request a change: #288 superseded by #293 (API 1.84.0, D-239, pmo 0102, CI green). The live-copy dry run passed only with stand-ins.
    - Baseline: no screen in the new app creates the project baseline (plan + costing + signed SOW). Only the old Django view and the demo seeds call prepare_baseline. This goes into the Planning line (5).
    - Deciders: AMG has no Product or Engineering decider, and only the PM holds the change decision. HELD for the design engineer.
    - Change notice: no template, recipients or storage. Use the Minutes pattern.
    - A stall after the PMO Lead review: the work stayed blocked until the PM pressed Continue.
    Round 3 sent. Line 5 (Planning) is queued with the baseline gap in scope, waiting for a free lane (max 3: 6, 7, 10).

117. 9 Dec ~02:00–08:10 — Internet/DNS outage: the Weekly report (10) and Request a change (7) builders were cut off mid-work, and the Log an issue (6) builder stalled. Resumed all three at 08:12 when the connection came back. Line 5 (Planning) is still queued for a free lane.

118. 9 Dec 08:20 — The backend engineer pushed lines 11–18 directly to main (3e2c2d5e), all rows 🟢. They took API 1.83.0, D-238, pmo 0101_go_live_sent_record and workflows 0124. Backed up (psl_fresh-2026-12-09-pre-lines-11-18.dump), deployed main to both checkouts, migrated, backend and worker restarted. Live now matches main.
    Renumbered the open lanes: #292 issues → 1.84.0, D-239, pmo 0102. #293 change → 1.85.0, D-240, pmo 0103. Weekly report → 1.86.0, D-241, pmo 0104 / workflows 0125.
    Note: row 13 says "Planning handoff auto-start". Check that it doesn't overlap line 5 (Planning, still queued with the baseline gap).

119. 9 Dec 09:00 — Design engineer decisions (PSL to confirm):
    1. RFP response is removed from Start work. Costing already does the price, approvals, submission and client decision. #289 is closed as superseded; a removal PR is queued.
    2. Changes are decided by the project's PM (own projects) or any PMO Lead (all projects), with no CTO step and no Product/Engineering deciders. The PM or the PMO Lead can log a change, and everyone sees who logged it. Sent to the change builder (company-wide rule, dry run with no stand-ins).
    3. Tola may read meeting notes, and on every line Tola suggests while people approve. Added as playbook step 4a (docs PR #294).
    Machine load reached ~270 with 13 local test runs. All builders were told: at most one targeted local test run at a time, CI for the rest. Queue: RFP removal, Planning (5), Minutes Tola reader, Escalation (9).
120. 9 Dec 09:30 — Log an issue (#292) merged on green CI and deployed: backup psl_fresh-2026-12-09-pre-292.dump, migrated pmo 0102, backend and worker restarted. No Start work form asks for a Reference any more; issues are ISS-001 per project; the Issues tab has the workbook card. PSL to confirm the D-239 defaults (closed rows not followed up, engineer matched by name among issue owners, PM or PMO Lead links the workbook).
    Planning (line 5) builder started: Tola drafts the plan from what the project holds, and the end of Planning creates the signed project baseline (the gap found overnight). Freed ~500 MB by dropping the finished issue builder's test databases (disk 3.5 GB). Waiting on CI: Weekly report (#295), RFP removal (#296). Request a change (#293) is finishing round 3.
121. 9 Dec 10:20 — Weekly report (#295) merged on green CI and deployed (backup pre-295, pmo 0104 + workflows 0125, API 1.86.0 live). The PM picks the project only; the week, template and name are automatic; Tola rewrites on return; the PM records the send.
    I merged main into #296 (RFP removal) twice and into #293 (Request a change) myself: kept both sides and regenerated the contracts. #296 is back in CI. #293's frontend tests fail on old change-form tests; its builder is fixing them, renumbering to API 1.88.0, and renaming its migration to pmo 0105. Planning will take 1.89.0.
    Disk fell to 2.6 GB. Removed the merged worktrees (eng-start, refs-issues, line-02; all pushed) and stale test DBs. Now 6.7 GB.
122. 9 Dec 10:50 — RFP response removal (#296) merged on green CI and deployed (backup pre-296, no migrations, API 1.87.0). Start work no longer offers RFP response. Request a change (#293) is in CI with fixed tests (API 1.88.0, pmo 0105).
    Planning (#297, API 1.89.0, D-243, no migrations) is built: Tola drafts the packet from Costing, and the PM agrees the baseline from Costing's signed SOW with no second approval round. It is blocked on a copy of live at two PSL gaps: the Product Owner/Engineering Lead planning decision routes, and the client signature rule. Asked the design engineer to remove the duplicate department steps and to accept the PM-recorded client signer as a labelled demo value.
123. 9 Dec 11:00 — Design engineer decision (PSL to confirm): Planning drops the Product Owner and Engineering Lead decision steps, because Costing's approvals cover them (the PMO Lead assigns, the PM does the rest). The client signer is whoever the PM records on Costing's client response, signing by email or signed PDF, applied company-wide by a product command as a demo value. Sent to the Planning builder (#297).
124. 9 Dec 11:15 — Browser walkthrough plan (design engineer): once lines 1–10 are all 🟢 after full runs on copies of live, I drive every line in the app's browser pane while the design engineer watches and signs in as each role when the work hands over (PM ↔ PMO Lead). Back up psl_fresh first. Escalation (line 9) builder started (API 1.90.0, D-244). Request a change (#293) re-merged with main after RFP removal and is back in CI.
125. 9 Dec 11:35 — PM meeting is at 14:00. The design engineer chose to hold Escalation (line 9). Nothing depends on it: no other line needs an escalation to start or finish. Its builder was stopped, and its unfinished work is saved as a local WIP commit (a905e1d0, branch fix/line-09-escalation, not pushed, not reviewed). Planning is now the only builder and is told to aim to push in about 60 minutes. Request a change (#293) was re-merged with the backend engineer's live QA fixes (fb1c82b4) and is back in CI; both deploy together.
126. 9 Dec 12:05 — Request a change (#293) merged on green CI and deployed with the backend engineer's live QA fixes (fb1c82b4): backup pre-293, pmo 0105 applied, API 1.88.0 live. The decider rule is code-only, so no command was needed on live. Planning's dry run on a copy of live reached verified with the delivery hand-off (Release work created); its PR is being pushed. Live commands after the Planning merge: migrate, then apply_client_signature_rules --tenant psl (list), then the same with --apply.
127. 9 Dec 12:45 — Planning (#297) merged on green CI and deployed: backup pre-297, pmo 0106 applied, API 1.89.0. Ran apply_client_signature_rules --tenant psl (list, then --apply) on live; the demo signer rule is now on 5 projects. The design engineer approved installing gunicorn 23.0.0 (from requirements.txt), and the live backend now runs gunicorn with 4 workers and 2 threads (launch.json). Under runserver, pages took 10–15 s and hit read_limited.
    Browser walkthrough with a new project, Lendora, from the client's PDF brief: line 1 done (PMO Lead logged the bid and assigned Camala). Costing: scope, estimate, costing, billing split, then PM, PMO Lead and Finance approvals; the CEO approval is next. Walkthrough findings are in the chat list (RFP wording, no-reference option, tick box shown late, unlabelled PM counts, out-of-scope mixed with assumptions, Tola leaves running costs, milestones and the split empty, page not refreshing after automatic stations, the approver sees "Billing split: Not read yet", the header shows the viewer as PM, the page reads each part twice).
128. 9 Dec 12:00 — Lendora walkthrough: the CEO approved, and Camala recorded the bid as Won on the Costing line's own Bid outcome station (no bid response work exists, so the outside-bid path applies). The award letter is a labelled demo PDF (delivery/connect/demo-files/demo-award-letter-lendora.pdf). Tola drafted the SOW cover and overview from the brief; Camala saved it, and the work now waits for the PMO Lead's SOW review. New findings: the step summary still says "send the bid response on the RFP response line" (the line was removed; wording only); a typed date doesn't register until the calendar is used; the page doesn't refresh after Record outcome; "We couldn't load this part of the page" shows after saving the SOW.
129. 9 Dec 12:20 — Lendora Costing finished (verified): PMO Lead approved the SOW, Camala recorded it sent by email and signed by Ojowa Odunayo (signed SOW is a labelled demo PDF). Engagement (work 6) started from Start work, Route A from the won bid; Tola's background steps finished up to Register.
    FIX AFTER THE DEMO (design engineer, 9 Dec): there is NO screen to add a project's primary client contact. The client page says "not available yet" and the old Django page is retired, but Engagement registration needs the contact. For the walkthrough, at the design engineer's instruction, the contact was recorded through the app's own API (POST /api/v1/clients/<case>/contacts) while signed in as Camala: Ojowa Odunayo, email ojowa.odunayo@lendora.example and role both labelled demo values, proof = the bid's won outcome (evidence 181). Build the screen first after the walkthrough.
    Other new findings: the Engagement page says "Continue the background work (More)" but More only offers Pause and Cancel; the finished Costing page still shows "Waiting" and "PM No action required" in the header; the screenshots/pane lag one step behind on dropdowns.
130. 9 Dec 12:50 — Lendora lines 6 and 7: Planning (work 7) is blocked by a hand-off race (the delivery hand-off ran before the agreed baseline existed); a builder is fixing it (fix/planning-handoff-race), then `resume_blocked_planning --work 7`. Issue ISS-001 (work 8) waits for its owner: setting an internal owner fails with 422 (the API rejects the empty recorder role the screen sends), sent to the same builder. Request a change CR-001 (work 9): all four team assessments recorded and accepted, and the change moved to the decision step.
    Getting there took four rounds of 422s. The form marks the five notes as optional, but every team needs all of them. Only Infra may answer production. Every team must answer cost, timeline and client with a firm Yes or No, because "Not known" holds the change at "Impact remains unknown". Infra and Security were re-recorded with No for timeline and client (Security also No for cost), as demo values. The "No" option has no visible or accessible label, and the page needs a reload after each save, or the next save fails with 409.
    The decision panel then failed with "We couldn't load this part of the page": it needed 1,321 database queries against a cap of 1,200, because it checks five decider roles × three verdicts one by one. #298 raises the panel's cap to 2,000 (checked read-only on live: Camala can approve or return for all five roles). FIX AFTER THE DEMO: batch those decider lookups.
131. 9 Dec 13:15 — #298 (change panel read cap) merged on green CI and deployed: backup pre-298, workflows 0126 (CEO leadership reads, from main) applied, backend and worker restarted. The CR-001 decision panel loads.
    Minutes (line 8, work 10 MTG-001): started as Camala from a labelled demo notes PDF (delivery/connect/demo-files/demo-kickoff-notes-lendora.pdf), audience Client. Tola can't read the notes yet (it waits on PSL allowing it), so the summary, one decision and two actions were typed in. The draft and the action list (ACT-001, ACT-002) are correct, and it was sent to the PMO Lead. The PMO Lead's panel then failed with read_limited (309 queries against a cap of 250): #299 raises it to 600 and is in CI.
    Weekly report (line 10, work 11): Tola collected, wrote and assembled the report unaided, and the PMO Lead (Kosisochukwu) approved it with a review note. Sending is BLOCKED: "Selected template version is not enabled by current document policy". Lendora's D11 storage rule only lists the change notice template. Design engineer decision (PSL to confirm): weekly reports and minutes use the same stand-in as change notices (the PM's internal inbox, 30 days, until PSL names client recipients). A builder is on it (fix/report-delivery-stand-in), with a repair command for existing projects.
    New findings: an action owned by the client (Lendora) can't be recorded, because only PSL attendees appear as owners; the minutes header says "With Unassigned" and the client-review steps say "Not on this path" while the minutes wait for the PMO Lead; the hour and minute options in the time picker have no labels; the weekly report covers last week (30 Nov–6 Dec), before Lendora existed; the PMO Lead gets no decide buttons on CR-001 (no change.decide on the project), although the rule says any PMO Lead may decide.
132. 9 Dec 13:32 — #299 (minutes panel read cap) merged on green CI and deployed (backup pre-299, workflows 0127 from main). Kosisochukwu approved the Minutes; they are now blocked by the same missing document delivery rule as the Weekly report, and the builder's stand-in fix will release both.
    CR-001: Camala approved once, and that one decision recorded all five roles (Product, Engineering, Client, Engineering Lead, Security Manager). The authorisation is refused with "Cost impact requires a current approved commercial revision": Engineering, QA and Infra said the change adds cost, and PSL hasn't confirmed how changes are re-priced (the screen says so). This is a real PSL business gap, so the change is held at Authorise; no value was invented. Finding: the confirm dialog says "No commercial item is linked" but still lets you press Record authorisation, and the refusal shows only as a small alert. The work tracking read also returned a 500 once.
    #300 (Planning hand-off race + issue owner, API 1.89.1) failed CI only on the frontend live-schema copy; I regenerated it (e87597ca), and it is back in CI.
133. 9 Dec 13:55 — BUILD AFTER THE DEMO (design engineer, 9 Dec): Minutes should start from a meeting TRANSCRIPT most of the time. Tola reads it, writes the summary, and suggests the decisions and actions (with owners and due dates); the PM confirms or changes them. The client may instead send the actions directly, so keep the typed path as an option. Today Tola can't read the notes ("once PSL allows it") and the PM types everything in. A sample transcript is in delivery/connect/demo-files/kickvale/kickvale-kickoff-transcript.pdf.
    Also: #300 deployed (Planning race fix + issue owner). Its resume_blocked_planning refuses work 7 because the stored finding is a list ("['Project candidate…']") and the check uses startswith: fix after the demo. Kickvale (betting company) document set made in delivery/connect/demo-files/kickvale/ (brief, award letter, signed SOW, kick-off notes, transcript, plus the scripts that make them).
134. 9 Dec 14:32 — #301 (report delivery stand-in) and #302 (Planning resume finding match) merged on green CI and deployed (backups pre-301, pre-302). apply_report_delivery_defaults --tenant psl: list, then --apply with --resume-work 11 and 10.
    LENDORA PLANNING VERIFIED: resume_blocked_planning --work 7 (list, then --apply), then "Continue background work" in the app, because the resume leaves the worker row held and that button is still needed. The delivery hand-off ran, and Release work (work 12, delivery-release/v1) was created and now waits for design, test and UAT evidence.
    Minutes (10) and Weekly report (11) are past the template block, but publishing is refused by the database guard psl_publication_factory_scope: "Exact same-case registered factory publication references required". FIX AFTER THE DEMO: find which condition the weekly report and minutes branches fail (e.g. the minutes branch needs a policy executor = the publisher, plus schedule grants). The two works keep retrying in the worker; pause them if the logs get noisy.
135. 9 Dec (after the PM meeting) — PSL decisions, relayed by the design engineer:
    - PSL APPROVED all the decisions made for them on 9 Dec. That covers the engagement roles (the PMO Lead assigns the PM, and the PM does the rest, including the project ID). It also covers the RFP response line removal, the issue defaults (D-239), Planning without the Product Owner and Engineering Lead steps, the client signer recorded by the PM, change decisions by the project PM or any PMO Lead, and the stand-in delivery to the PM's internal inbox for change notices, weekly reports and minutes. None of these is labelled "PSL to confirm" any more.
    - PSL ALLOWS Tola to read meeting notes and transcripts, and to suggest the summary, decisions and actions. The PM still confirms. This unblocks "Minutes from a transcript" (item 133).
    - Still open with PSL: how a change with cost impact is re-priced (CR-001 is held at Authorise), and who receives client documents (the stand-in remains until then).
    Freed 6 GB by removing six merged worktrees (lines 2, 5, 8 and 10, the resume finding fix, the Planning race fix). Disk is at 12 GB free.
    Three lanes started: (1) Minutes and Weekly report sending, (2) the client contact screen, (3) the small fixes from the walkthrough. Minutes from a transcript is queued behind lane 1, because both touch the minutes.
136. 9 Dec 18:00 — Client contact screen (#303) merged on green CI and deployed. It came with the backend engineer's lines 11–18 fixes (a831920e and earlier), with no new migrations. Backup psl_fresh-2026-12-09-pre-303.dump; backend and worker restarted. Checked live as Camala: Lendora's client page shows "Project contacts" with Ojowa Odunayo and an "Add project contact" form. The form has client, name, email, role and the proof record; nothing was saved. Engagement's "contact missing" message now links to the page. The first page loads after the restart took 5–11 s.
    FINDING: the proof dropdown lists "Recorded decision (1 of 13)" … "(13 of 13)" plus "Bid outcome", with no way to tell which decision is which. The options API returns only the record kind and version. Fix: the API gives a plain title and date for each (e.g. "SOW approved · 9 Dec") and the dropdown shows them, with the won bid outcome first. Also: there is no phone field or primary toggle (the newest contact is primary), because the API has neither.
137. 9 Dec ~19:00 — The design engineer is napping for 2 hours and asked for every raised issue to be done.
    - The network dropped twice (ECONNRESET), and two builders were restarted each time.
    - Walkthrough fixes (#304, API 1.93.0, D-247) merged on green CI and deployed: backup pre-304, no migrations, backend and worker restarted.
    - 13 of 15 done. Item 7 (client-owned actions) is moved to the minutes-from-transcript build, because Tola will suggest client owners there. Item 3 (409 after a save) was not reproduced: the page already re-reads after each write, so recheck on the next live run.
    - Checked live on CR-001 as Camala. The authorisation now says in plain words why it can't be recorded ("This change adds cost, so it needs an approved commercial item linked first…") instead of offering the button.
    - New findings: the change page took about 20 s to load after the restart. The decide forms still show after all five roles approved.
    - Escalation (line 9) builder started from the saved WIP (a905e1d0) on fix/line-09-escalation-v2 (API 1.95.0). The contact proof names fix (#305) is rebasing onto 1.94.0.
138. 9 Dec ~20:00 — Contact proof names (#305, API 1.94.0) merged on green CI and deployed: backup pre-305, no migrations, backend and worker restarted. Checked live on Lendora: the proof list now starts with "Bid outcome · Won · 9 Dec 2026", and the other records show their own wording and date (setup rules and templates), with no more "Recorded decision (n of 13)".
    Minutes from a transcript builder started (feat/minutes-from-transcript, API 1.96.0). It includes client-owned actions (walkthrough item 7) and the PSL permission for Tola to read transcripts. Running now: the sending fix, Escalation, and minutes from a transcript.

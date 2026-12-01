# Design fidelity run summary

Checker: software-factory design/fidelity, pass rule coverage 100% and visual >= 90. App: origin/main production build, mock API.

- Boards in manifest: 587
- Checked by the tool: 439 (passed 2, failed 437)
- Interaction only (screenshot + DOM text captured, manual compare): 68
- Could not run / unmapped: 80

## Per screen

| Screen | Boards | Avg visual | Avg coverage | Worst board (visual) | Top recurring differences |
|---|---|---|---|---|---|
| SCR-01 | 7 | 79 | 61% | SCR-01-mobile-lead (56.6) | missing: tab "done n" (5/7); style: text colour #000000 on the board, #1F2427 on the page (4/7); moved:  "text "psl factory"" (4/7); text: link "start" (page says "Start work") (4/7) |
| SCR-02 | 26 | 84 | 90% | SCR-02-mobile-verified (67.8) | style: text size Npx on the board, Npx on the page (15/26); style: text colour #FFFFFF on the board, #C8CDD0 on the page (13/26); style: coloured bar under it on the board (#C8401C), none on the page (13/26); style: weight 400 on the board, 600 on the page (13/26) |
| SCR-03 | 10 | 73 | 36% | SCR-03-mobile (64.5) | style: text size Npx on the board, Npx on the page (9/10); missing: text "₦n,n,n.n" (6/10); missing: text "—" (6/10); missing: text "verified" (6/10) |
| SCR-05 | 10 | 78 | 39% | SCR-05-mobile-thread (66.5) | missing: text "tunde bello · pmo" (5/10); missing: button "+ new request" (5/10); missing: text "today" (5/10); missing: button "attach a file" (5/10) |
| SCR-06 | 2 | 73 | 46% | SCR-06-mobile (69.9) | missing: text "planning" (2/2); missing: text "release" (2/2); missing: text "closing" (2/2); missing: text "on track" (2/2) |
| SCR-07 | 2 | 86 | 78% | SCR-07-desktop (84.9) | missing: text "tunde bello · pmo" (1/2); missing: text "pm tunde bello · route a from rfp-n · n pieces of " (1/2); missing: text "invoices verified" (1/2); missing: text "n" (1/2) |
| SCR-08 | 4 | 76 | 20% | SCR-08-desktop-returned (71.8) | style: text size Npx on the board, Npx on the page (4/4); missing: tablist "project" (3/4); missing: tab "journey" (3/4); missing: tab "money" (3/4) |
| SCR-09 | 4 | 78 | 26% | SCR-09-desktop-error (75.5) | missing: link "overview" (2/4); missing: link "setup" (2/4); missing: text "ngozi eze · hr lead" (2/4); missing: heading "import payroll inputs" (2/4) |
| SCR-10 | 2 | 82 | 100% | SCR-10-mobile (79.6) | style: text colour #000000 on the board, #1F2427 on the page (2/2); moved:  "link "start work"" (1/2); moved:  "link "more ways to start"" (1/2); moved:  "text "ada okafor · finance lead"" (1/2) |
| SCR-11 | 2 | 81 | 78% | SCR-11-desktop (79.3) | missing: button "filter" (2/2); style: capitals on the page, not on the board (2/2); style: text colour #000000 on the board, #1F2427 on the page (2/2); missing: text "tunde bello · pmo" (1/2) |
| SCR-12 | 2 | 81 | 43% | SCR-12-desktop (80.7) | missing: text "verified n nov" (2/2); missing: text "stage n · uat" (2/2); missing: text "awaiting finance decision" (2/2); missing: text "held · owner needed" (2/2) |
| SCR-13 | 14 | 79 | 32% | SCR-13-mobile-fields (70.1) | missing: link "start work" (7/14); missing: link "more ways to start" (7/14); missing: link "start" (7/14); style: text size Npx on the board, Npx on the page (6/14) |
| SCR-14 | 2 | 73 | 39% | SCR-14-desktop (72.3) | missing: tablist "my work" (2/2); missing: tab "needs me n" (2/2); missing: tab "waiting on others n" (2/2); missing: tab "done n" (2/2) |
| SCR-15 | 6 | 80 | 43% | SCR-15-mobile (72.1) | style: underlined on the page, not on the board (4/6); missing: text "finance lead · ada.okafor@psl.example" (2/6); missing: link "alert settings whatsapp and email, quiet hours" (2/6); missing: link "my roles finance lead · lagoon health, harmattan b" (2/6) |
| SCR-16 | 16 | 82 | 61% | SCR-16-desktop-team-input (63.8) | style: text size Npx on the board, Npx on the page (12/16); missing: text "tunde bello · pmo" (8/16); style: text colour #FFFFFF on the board, #C8CDD0 on the page (8/16); style: coloured bar under it on the board (#C8401C), none on the page (8/16) |
| SCR-17 | 6 | 73 | 66% | SCR-17-mobile-setup (54.6) | moved:  "text "psl factory"" (6/6); style: text size Npx on the board, Npx on the page (4/6); missing: text "ada.okafor@psl.example" (2/6); missing: text "check your email. if ada.okafor@psl.example has an" (2/6) |
| SCR-18 | 4 | 73 | 26% | SCR-18-mobile-permission (69.2) | missing: table "(table)" (2/4); missing: text "finance" (2/4); missing: complementary "(side panel)" (2/4); style: weight 400 on the board, 600 on the page (2/4) |
| SCR-19 | 2 | 71 | 24% | SCR-19-desktop (67.6) | missing: text "n nov n" (2/2); missing: link "mark complete" (2/2); style: text size Npx on the board, Npx on the page (2/2); missing: text "tunde bello · pmo" (1/2) |
| SCR-20 | 2 | 74 | 44% | SCR-20-mobile (69.3) | missing: text "state" (2/2); missing: text "issued" (2/2); missing: button "remove state filter" (2/2); missing: link "clear all" (2/2) |
| SCR-21 | 4 | 78 | 22% | SCR-21-mobile (68.9) | missing: link "start work" (2/4); missing: link "more ways to start" (2/4); missing: text "admin · sample" (2/4); missing: heading "deactivate kunle ade" (2/4) |
| SCR-22 | 2 | 88 | 84% | SCR-22-desktop (87.3) | style: text colour #000000 on the board, #1F2427 on the page (2/2); missing: text "tunde bello · pmo" (1/2); missing: text "n projects" (1/2); missing: columnheader "next milestone" (1/2) |
| SCR-24 | 2 | 54 | 33% | SCR-24-mobile (51.8) | missing: dialog "assign accountable pm" (2/2); missing: text "tamarind loans · tl-rfp-n-n" (2/2); missing: text "×" (2/2); missing: text "accountable pm" (2/2) |
| SCR-25 | 10 | 78 | 62% | SCR-25-desktop (70.9) | style: text size Npx on the board, Npx on the page (9/10); style: weight 400 on the board, 600 on the page (7/10); missing: link "lagoon health" (5/10); style: text colour #FFFFFF on the board, #C8CDD0 on the page (5/10) |
| SCR-26 | 8 | 68 | 21% | SCR-26-desktop-accepted (64) | style: text size Npx on the board, Npx on the page (8/8); missing: text "deadline n nov · n days" (5/8); missing: text "r-n · rfp p.n" (5/8); style: underlined on the board, not on the page (5/8) |
| SCR-27 | 6 | 67 | 35% | SCR-27-desktop-adjust (31.6) | style: text size Npx on the board, Npx on the page (5/6); missing: text "₦n,n,n.n" (4/6); style: text colour #1F2427 on the board, #4A5357 on the page (4/6); missing: text "tunde bello · pmo" (3/6) |
| SCR-28 | 12 | 78 | 61% | SCR-28-desktop (64.9) | style: text size Npx on the board, Npx on the page (10/12); style: weight 400 on the board, 600 on the page (7/12); missing: link "projects" (6/12); missing: link "lagoon health" (6/12) |
| SCR-29 | 2 | 82 | 84% | SCR-29-mobile (77.9) | missing: button "filter" (2/2); style: capitals on the page, not on the board (2/2); style: text colour #000000 on the board, #1F2427 on the page (2/2); missing: text "actions come from confirmed minutes. changing an o" (1/2) |
| SCR-30 | 8 | 81 | 66% | SCR-30-mobile-verified (67.8) | style: text size Npx on the board, Npx on the page (8/8); missing: text "tunde bello · pmo" (4/8); missing: link "projects" (4/8); missing: link "lagoon health" (4/8) |
| SCR-31 | 18 | 79 | 43% | SCR-31-mobile-go-live-note (74.8) | style: text size Npx on the board, Npx on the page (18/18); style: weight 400 on the board, 600 on the page (10/18); missing: text "tunde bello · pmo" (9/18); missing: text "projects / lagoon health / registers / changes / c" (9/18) |
| SCR-32 | 2 | 75 | 36% | SCR-32-desktop (71.9) | missing: link "send reminder" (2/2); style: text size Npx on the board, Npx on the page (2/2); missing: text "bisi adeyemi · finance" (1/2); missing: text "finance / payments / inv-n · reminder" (1/2) |
| SCR-33 | 2 | 84 | 19% | SCR-33-mobile (79.7) | missing: text "what went well" (2/2); missing: text "uat finished on time; the client's team responded " (2/2); missing: text "what didn't" (2/2); missing: text "older android phones weren't in the test plan, so " (2/2) |
| SCR-34 | 2 | 75 | 36% | SCR-34-mobile (73.9) | missing: link "start work" (1/2); missing: link "more ways to start" (1/2); missing: text "admin · sample" (1/2); missing: button "filter" (1/2) |
| SCR-35 | 4 | 81 | 38% | SCR-35-desktop-detail (72.6) | missing: text "tunde bello · pmo" (2/4); missing: text "billing email" (2/4); missing: text "billing address" (2/4); missing: link "save client details" (2/4) |
| SCR-36 | 2 | 73 | 15% | SCR-36-mobile (67.3) | missing: text "done" (2/2); missing: text "n of n" (2/2); missing: text "waiting" (2/2); missing: text "n of n accounts imported" (2/2) |
| SCR-37 | 2 | 74 | 27% | SCR-37-desktop (71.9) | missing: link "setup" (1/2); missing: text "ngozi eze · hr lead" (1/2); missing: text "restricted to hr roles. finance only ever sees bus" (1/2); missing: search "(search area)" (1/2) |
| SCR-38 | 4 | 81 | 68% | SCR-38-mobile (75.3) | style: text size Npx on the board, Npx on the page (3/4); missing: text "tunde bello · pmo" (2/4); missing: text "not yet" (2/4); moved:  "text "projects / lagoon health"" (2/4) |
| SCR-39 | 8 | 77 | 12% | SCR-39-desktop-example (57.2) | style: text size Npx on the board, Npx on the page (7/8); missing: text "worked examples" (6/8); missing: text "what changes" (5/8); missing: text "₦n,n" (5/8) |
| SCR-40 | 8 | 75 | 39% | SCR-40-mobile-draft (72.2) | style: text size Npx on the board, Npx on the page (8/8); style: weight 400 on the board, 600 on the page (5/8); missing: complementary "(side panel)" (4/8); style: text colour #FFFFFF on the board, #C8CDD0 on the page (4/8) |
| SCR-41 | 4 | 73 | 34% | SCR-41-mobile (67.5) | style: text size Npx on the board, Npx on the page (4/4); missing: text "start date" (3/4); style: coloured bar under it on the board (#1F2427), none on the page (3/4); missing: text "pre-sale / engagements / en-n" (2/4) |
| SCR-42 | 10 | 71 | 26% | SCR-42-desktop-record (36) | style: text size Npx on the board, Npx on the page (10/10); missing: text "tunde bello · pmo" (5/10); missing: text "projects / tamarind loans / planning · pln-n" (5/10); missing: link "projects" (5/10) |
| SCR-43 | 2 | 77 | 51% | SCR-43-desktop (74.7) | missing: link "open the handover" (2/2); style: text size Npx on the board, Npx on the page (2/2); missing: text "tunde bello · pmo" (1/2); missing: text "projects / tamarind loans / delivery" (1/2) |
| SCR-44 | 12 | 77 | 34% | SCR-44-desktop-decision (70) | style: text size Npx on the board, Npx on the page (12/12); style: text colour #1F2427 on the board, #FFFFFF on the page (7/12); style: outlined on the board, no outline on the page (7/12); missing: text "projects / tamarind loans / delivery / rel-n" (6/12) |
| SCR-45 | 10 | 72 | 38% | SCR-45-desktop-accepted (66.7) | style: text size Npx on the board, Npx on the page (10/10); style: weight 400 on the board, 600 on the page (7/10); missing: text "tunde bello · pmo" (5/10); missing: text "projects / tamarind loans / delivery / glv-n" (5/10) |
| SCR-46 | 12 | 76 | 33% | SCR-46-mobile-not-met (72.3) | style: text size Npx on the board, Npx on the page (12/12); style: outlined on the board, no outline on the page (7/12); missing: text "tunde bello · pmo" (6/12); missing: text "projects / tamarind loans / delivery / hyp-n" (6/12) |
| SCR-47 | 6 | 76 | 39% | SCR-47-desktop-uncertain (73.2) | style: text size Npx on the board, Npx on the page (6/6); style: weight 400 on the board, 600 on the page (4/6); missing: text "tunde bello · pmo" (3/6); missing: text "projects / tamarind loans / delivery / arc-n" (3/6) |
| SCR-48 | 8 | 74 | 33% | SCR-48-mobile-record (70) | style: text size Npx on the board, Npx on the page (8/8); missing: text "tunde bello · pmo" (4/8); missing: text "projects / tamarind loans / delivery / hnd-n" (4/8); missing: link "projects" (4/8) |
| SCR-49 | 10 | 76 | 38% | SCR-49-mobile-decision (69) | style: text size Npx on the board, Npx on the page (10/10); style: outlined on the board, no outline on the page (6/10); missing: link "projects" (5/10); missing: text "pm tunde bello" (5/10) |
| SCR-50 | 10 | 78 | 40% | SCR-50-mobile-record (72.5) | style: text size Npx on the board, Npx on the page (10/10); missing: text "projects / harmattan bank / emergency · emg-n" (5/10); missing: link "projects" (5/10); missing: text "n · preauthorise" (5/10) |
| SCR-51 | 12 | 73 | 42% | SCR-51-desktop-decide (66.9) | style: text size Npx on the board, Npx on the page (12/12); missing: text "projects / lagoon health / registers / escalations" (6/12); missing: link "projects" (6/12); missing: link "lagoon health" (6/12) |
| SCR-52 | 10 | 80 | 55% | SCR-52-mobile-drafting (71.2) | style: text size Npx on the board, Npx on the page (9/10); missing: text "overview / leadership reports / rpt-m-n-n" (5/10); missing: complementary "(side panel)" (5/10); moved:  "link "start work"" (5/10) |
| SCR-53 | 20 | 75 | 35% | SCR-53-desktop-verified (64) | style: text size Npx on the board, Npx on the page (20/20); style: weight 400 on the board, 600 on the page (11/20); missing: text "finance / month-end / management accounts · acc-n" (10/20); missing: text "sample data" (10/20) |
| SCR-54 | 12 | 78 | 38% | SCR-54-desktop-export (74.4) | style: text size Npx on the board, Npx on the page (12/12); missing: text "finance / schedules / sch-n" (6/12); missing: text "sample data" (6/12); missing: text "n" (6/12) |
| SCR-55 | 14 | 78 | 40% | SCR-55-mobile-schedule-review (72.8) | style: text size Npx on the board, Npx on the page (14/14); style: text colour #FFFFFF on the board, #4A5357 on the page (8/14); missing: text "finance / schedules / assets · ppe-n" (7/14); missing: text "sample data" (7/14) |
| SCR-56 | 14 | 76 | 32% | SCR-56-desktop-group-review (71.5) | style: text size Npx on the board, Npx on the page (14/14); missing: text "finance / forecasts / fc-n" (7/14); missing: text "sample data" (7/14); missing: complementary "(side panel)" (7/14) |
| SCR-57 | 14 | 73 | 36% | SCR-57-desktop-result-review (62.2) | style: text size Npx on the board, Npx on the page (14/14); missing: text "n" (8/14); missing: text "finance / bu totals / bu-n" (7/14); missing: text "sample data" (7/14) |
| SCR-58 | 12 | 80 | 39% | SCR-58-mobile-review (77.4) | style: text size Npx on the board, Npx on the page (12/12); missing: text "finance / ledger sources / led-n" (6/12); missing: text "sample data" (6/12); missing: text "n" (6/12) |
| SCR-59 | 18 | 78 | 39% | SCR-59-mobile-totals-review (70.1) | style: text size Npx on the board, Npx on the page (18/18); style: weight 400 on the board, 600 on the page (10/18); missing: text "payroll · restricted / pay-n" (9/18); missing: text "hr roles only" (9/18) |

## Ten worst screens (lowest average visual)

- SCR-24: average visual 54 over 2 boards
- SCR-27: average visual 67 over 6 boards
- SCR-26: average visual 68 over 8 boards
- SCR-42: average visual 71 over 10 boards
- SCR-19: average visual 71 over 2 boards
- SCR-45: average visual 72 over 10 boards
- SCR-57: average visual 73 over 14 boards
- SCR-06: average visual 73 over 2 boards
- SCR-41: average visual 73 over 4 boards
- SCR-51: average visual 73 over 12 boards

## Cross-screen patterns (same difference on many screens, so one shared fix)

| Difference | Boards | Screens |
|---|---|---|
| style: underlined on the board, not on the page | 205 | 54 |
| style: weight 400 on the board, 600 on the page | 211 | 52 |
| text: link "start" (page says "Start work") | 201 | 52 |
| style: text size Npx on the board, Npx on the page | 358 | 46 |
| missing: complementary "(side panel)" | 141 | 33 |
| moved:  "main area """ | 53 | 33 |
| style: capitals on the board, not on the page | 67 | 32 |
| style: text colour #FFFFFF on the board, #C8CDD0 on the page | 170 | 31 |
| style: coloured bar under it on the board (#C8401C), none on the page | 170 | 31 |
| missing: text "tunde bello · pmo" | 101 | 31 |
| moved:  "table """ | 47 | 29 |
| moved:  "link "start work"" | 52 | 27 |
| moved:  "link "more ways to start"" | 51 | 26 |
| style: outlined on the board, no outline on the page | 76 | 22 |
| style: capitals on the page, not on the board | 55 | 22 |
| style: text colour #FFFFFF on the board, #1F2427 on the page | 49 | 22 |
| style: coloured bar under it on the board (#1F2427), none on the page | 47 | 22 |
| missing: text "next" | 50 | 20 |
| style: font IBM Plex Mono on the board, IBM Plex Sans on the page | 27 | 19 |
| style: bar under it on the page (#1F2427), none on the board | 45 | 18 |
| style: text colour #1F2427 on the board, #4A5357 on the page | 44 | 18 |
| style: font Archivo on the board, IBM Plex Sans on the page | 35 | 18 |
| missing: text "n" | 64 | 17 |
| missing: text "done" | 32 | 17 |
| missing: link "ask tola" | 23 | 17 |
| missing: link "← my work" | 63 | 16 |
| missing: text "working" | 33 | 16 |
| missing: text "uploaded · n kb" | 32 | 16 |
| size: table "table" | 30 | 16 |
| style: weight 600 on the board, 400 on the page | 26 | 16 |
| missing: table "(table)" | 22 | 16 |
| style: text colour #FFFFFF on the board, #4A5357 on the page | 61 | 15 |
| moved:  "text "ada okafor · finance lead"" | 35 | 14 |
| text: text "ada okafor · finance lead" (page says "Account menu: Ada Okafor · Fin") | 35 | 14 |
| style: font IBM Plex Sans on the board, IBM Plex Mono on the page | 21 | 14 |
| missing: link "projects" | 68 | 13 |
| missing: tablist "project" | 63 | 13 |
| style: font IBM Plex Sans on the board, Archivo on the page | 35 | 13 |
| style: text colour #000000 on the board, #1F2427 on the page | 29 | 13 |
| missing: text "₦n,n,n.n" | 26 | 13 |

## Interaction-only boards (not scored)

| Board | Screen | Steps | Result |
|---|---|---|---|
| main__SCR-01-desktop-filter | SCR-01 | click Filter | interaction (manual compare): steps performed |
| main__SCR-01-mobile-filter | SCR-01 | click Filter | interaction (manual compare): steps performed |
| main__SCR-03-desktop-done | SCR-03 | choose the "client email" evidence radio, press Approve v2 | interaction (manual compare): steps performed |
| main__SCR-03-desktop-stale | SCR-03 | set cookie psl_mock_decide=stale, choose evidence, press Approve v2 | interaction (manual compare): steps performed |
| main__SCR-03-mobile-done | SCR-03 | choose the "client email" evidence radio, press Approve v2 | interaction (manual compare): steps performed |
| main__SCR-03-mobile-stale | SCR-03 | set cookie psl_mock_decide=stale, choose evidence, press Approve v2 | interaction (manual compare): steps performed |
| main__SCR-04-desktop-accounts | SCR-04 | Start work, choose the "accounts" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-bu | SCR-04 | Start work, choose the "bu" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-change | SCR-04 | Start work, choose the "change" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-desktop-escalation | SCR-04 | Start work, choose the "escalation" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-forecast | SCR-04 | Start work, choose the "forecast" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-incident | SCR-04 | Start work, choose the "incident" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-issue | SCR-04 | Start work, choose the "issue" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-desktop-leadership | SCR-04 | Start work, choose the "leadership" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-desktop-ledger | SCR-04 | Start work, choose the "ledger" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-lines | SCR-04 | click Start work (chooser lists lines) | interaction (manual compare): steps performed |
| main__SCR-04-desktop-minutes | SCR-04 | Start work, choose the "minutes" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-desktop-payroll | SCR-04 | Start work, choose the "payroll" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-ppe | SCR-04 | Start work, choose the "ppe" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-schedules | SCR-04 | Start work, choose the "schedules" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-validation | SCR-04 | open a start form and press submit with required fields empty | interaction (manual compare): steps partly performed |
| main__SCR-04-desktop-weekly | SCR-04 | Start work, choose "Weekly client report", Next | interaction (manual compare): steps performed |
| main__SCR-04-desktop | SCR-04 | click "Start work" in the top nav (phone: bar button) | interaction (manual compare): steps performed |
| main__SCR-04-mobile-accounts | SCR-04 | Start work, choose the "accounts" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-bu | SCR-04 | Start work, choose the "bu" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-change | SCR-04 | Start work, choose the "change" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-mobile-escalation | SCR-04 | Start work, choose the "escalation" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-forecast | SCR-04 | Start work, choose the "forecast" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-incident | SCR-04 | Start work, choose the "incident" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-issue | SCR-04 | Start work, choose the "issue" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-mobile-leadership | SCR-04 | Start work, choose the "leadership" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-mobile-ledger | SCR-04 | Start work, choose the "ledger" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-lines | SCR-04 | click Start work (chooser lists lines) | interaction (manual compare): steps performed |
| main__SCR-04-mobile-minutes | SCR-04 | Start work, choose the "minutes" line, Next | interaction (manual compare): steps performed |
| main__SCR-04-mobile-payroll | SCR-04 | Start work, choose the "payroll" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-ppe | SCR-04 | Start work, choose the "ppe" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-schedules | SCR-04 | Start work, choose the "schedules" line, Next | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-validation | SCR-04 | open a start form and press submit with required fields empty | interaction (manual compare): steps partly performed |
| main__SCR-04-mobile-weekly | SCR-04 | Start work, choose "Weekly client report", Next | interaction (manual compare): steps performed |
| main__SCR-04-mobile | SCR-04 | click "Start work" in the top nav (phone: bar button) | interaction (manual compare): steps performed |
| main__SCR-13-desktop-validation | SCR-13 | press Add delegation, then Save with required fields empty | interaction (manual compare): steps partly performed |
| main__SCR-13-mobile-validation | SCR-13 | press Add delegation, then Save with required fields empty | interaction (manual compare): steps partly performed |
| main__SCR-16-desktop-rfp-outcome-lost | SCR-16 | choose the "lost" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-desktop-rfp-outcome-pending | SCR-16 | choose the "pending" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-desktop-rfp-outcome-unknown | SCR-16 | choose the "unknown" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-desktop-success | SCR-16 | fill the form and press Record | interaction (manual compare): steps partly performed |
| main__SCR-16-desktop-validation | SCR-16 | press Record with fields empty | interaction (manual compare): steps partly performed |
| main__SCR-16-mobile-rfp-outcome-lost | SCR-16 | choose the "lost" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-mobile-rfp-outcome-pending | SCR-16 | choose the "pending" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-mobile-rfp-outcome-unknown | SCR-16 | choose the "unknown" outcome in the form | interaction (manual compare): steps partly performed |
| main__SCR-16-mobile-success | SCR-16 | fill the form and press Record | interaction (manual compare): steps partly performed |
| main__SCR-16-mobile-validation | SCR-16 | press Record with fields empty | interaction (manual compare): steps partly performed |
| main__SCR-17-desktop-error | SCR-17 | enter any username/password other than the sample pair and submit | interaction (manual compare): steps performed |
| main__SCR-17-mobile-error | SCR-17 | enter any username/password other than the sample pair and submit | interaction (manual compare): steps performed |
| main__SCR-21-desktop-invite | SCR-21 | press Invite | interaction (manual compare): steps partly performed |
| main__SCR-21-mobile-invite | SCR-21 | press Invite | interaction (manual compare): steps partly performed |
| main__SCR-23-desktop | SCR-23 | Start work, choose the received-RFP line | interaction (manual compare): steps performed |
| main__SCR-23-mobile | SCR-23 | Start work, choose the received-RFP line | interaction (manual compare): steps performed |
| main__SCR-25-desktop-invalid | SCR-25 | press Send (mock answers 422) | interaction (manual compare): steps performed |
| main__SCR-25-mobile-invalid | SCR-25 | press Send (mock answers 422) | interaction (manual compare): steps performed |
| main__SCR-26-desktop-edit | SCR-26 | open a row and press Edit | interaction (manual compare): steps partly performed |
| main__SCR-26-desktop-reject | SCR-26 | press Reject on a review | interaction (manual compare): steps partly performed |
| main__SCR-26-mobile-edit | SCR-26 | open a row and press Edit | interaction (manual compare): steps partly performed |
| main__SCR-26-mobile-reject | SCR-26 | press Reject on a review | interaction (manual compare): steps partly performed |
| main__SCR-27-desktop-ask | SCR-27 | press Ask Tola | interaction (manual compare): steps partly performed |
| main__SCR-27-mobile-ask | SCR-27 | press Ask Tola | interaction (manual compare): steps partly performed |
| finance__SCR-20-desktop-record | SCR-20 | open a row and press Record receipt | interaction (manual compare): steps partly performed |
| finance__SCR-20-mobile-record | SCR-20 | open a row and press Record receipt | interaction (manual compare): steps partly performed |

## Could not run / unmapped

| Board | Screen | Why |
|---|---|---|
| main__AGENT-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__DELIVERY-flow-desktop | None | unmapped: Not a screen state board (flow / concept / index board): nothing to compare to a built route. |
| main__FINANCE-moved-desktop | None | unmapped: Not a screen state board (flow / concept / index board): nothing to compare to a built route. |
| main__J04-desktop | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__J04-mobile | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__LINE-commercial-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-archive-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-closure-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-go-live-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-handover-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-hypercare-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-delivery-release-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-engagement-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-planning-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-change-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-emergency-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-escalation-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-finance-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-issues-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-leadership-report-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-minutes-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-pmo-weekly-report-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINE-rfp-response-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__LINES-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| main__MYWORK-queue-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__Main | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__NAV-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__PMO-flow-desktop | None | unmapped: Not a screen state board (flow / concept / index board): nothing to compare to a built route. |
| main__PRESALE-flow-desktop | None | unmapped: Not a screen state board (flow / concept / index board): nothing to compare to a built route. |
| main__SCR-01-empty-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-01-floor-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-03-desktop-payment-exception | SCR-03 | unmapped: No fixture for a payment-exception decision found in the mock (no W/task fixture mentions it). |
| main__SCR-03-done-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-03-mobile-payment-exception | SCR-03 | unmapped: No fixture for a payment-exception decision found in the mock (no W/task fixture mentions it). |
| main__SCR-04-progress-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-04-start-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-06-overview-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SCR-15-desktop-email | SCR-15 | unmapped: Board is the email alert (off-app message design); no route. |
| main__SCR-15-desktop-whatsapp | SCR-15 | unmapped: Board is the WhatsApp alert (off-app message design); no route. |
| main__SCR-15-mobile-email | SCR-15 | unmapped: Board is the email alert (off-app message design); no route. |
| main__SCR-15-mobile-whatsapp | SCR-15 | unmapped: Board is the WhatsApp alert (off-app message design); no route. |
| main__SCR-26-team-input-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__SITEMAP-desktop | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__STATES-desktop | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__STATES-mobile | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__UPLOAD-concepts | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| main__a-item | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__a-phone | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__a-queue | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__b-item | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__b-phone | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__b-queue | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__c-assistant | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__c-item | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__c-phone | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__c-queue | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__d-item | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__d-phone | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__d-queue | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__mascot-family | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| main__mascot-poses | None | unmapped: Not a screen state board (other / concept / index board): nothing to compare to a built route. |
| finance__FINANCE-flow-desktop | None | unmapped: Not a screen state board (flow / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-accounts-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-bu-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-forecast-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-ledger-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-payroll-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-ppe-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__LINE-finance-schedules-desktop | None | unmapped: Not a screen state board (line / concept / index board): nothing to compare to a built route. |
| finance__Main | None | unmapped: Not a screen state board (concept / concept / index board): nothing to compare to a built route. |
| finance__SCR-02-desktop-evidence-asked | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-02-desktop-evidence-supplied | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-02-desktop-returned | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-02-mobile-evidence-asked | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-02-mobile-evidence-supplied | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-02-mobile-returned | SCR-02 | unmapped: Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). |
| finance__SCR-53-desktop-quarantined | SCR-53 | unmapped: No quarantined-state fixture found in accounts.mjs or accounts-publish.mjs. |
| finance__SCR-53-mobile-quarantined | SCR-53 | unmapped: No quarantined-state fixture found in accounts.mjs or accounts-publish.mjs. |
| finance__SCR-54-desktop-withdrawn | SCR-54 | unmapped: No withdrawn-state fixture: 4205 verified offers Withdraw approval only; no post-withdraw item. |
| finance__SCR-54-mobile-withdrawn | SCR-54 | unmapped: No withdrawn-state fixture: 4205 verified offers Withdraw approval only; no post-withdraw item. |
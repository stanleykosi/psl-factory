# Fidelity manifest summary

Generated 30 Nov 2026 from origin/main (e2e specs, mock fixtures, mock header comments) and the board files. Read-only: nothing was run, no server started, no fidelity runs.

Boards: **587** (444 main canvas + 143 finance canvas). Entries in `manifest.json`.

## Totals

| Class | Boards | Meaning |
|---|---|---|
| high | 259 | URL and cookies taken straight from an e2e spec or a mock fixture comment that names the state |
| medium | 132 | Route and fixture clear, state match inferred (board title or fixture label) |
| low | 48 | Best guess; check the capture before trusting the score |
| interaction | 68 | `page` is null: state exists in the app but only after a click/submit. `entry_page` and `steps` say how; the tool cannot do this by URL alone |
| unmapped | 80 | `page` is null: no fixture, off-app board, or not a screen board (see below) |

Mapped to a URL the tool can capture directly: **439** (high+medium+low). Interaction-only: **68**. No route: **80**.

## By screen

| Screen | Boards | high | medium | low | interaction | unmapped |
|---|---|---|---|---|---|---|
| SCR-01 | 9 | 4 | 3 | 0 | 2 | 0 |
| SCR-02 | 32 | 24 | 2 | 0 | 0 | 6 |
| SCR-03 | 16 | 4 | 0 | 6 | 4 | 2 |
| SCR-04 | 34 | 0 | 0 | 0 | 34 | 0 |
| SCR-05 | 10 | 2 | 8 | 0 | 0 | 0 |
| SCR-06 | 2 | 1 | 1 | 0 | 0 | 0 |
| SCR-07 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-08 | 4 | 4 | 0 | 0 | 0 | 0 |
| SCR-09 | 4 | 0 | 2 | 2 | 0 | 0 |
| SCR-10 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-11 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-12 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-13 | 16 | 8 | 4 | 2 | 2 | 0 |
| SCR-14 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-15 | 10 | 4 | 0 | 2 | 0 | 4 |
| SCR-16 | 26 | 2 | 12 | 2 | 10 | 0 |
| SCR-17 | 8 | 2 | 4 | 0 | 2 | 0 |
| SCR-18 | 4 | 0 | 4 | 0 | 0 | 0 |
| SCR-19 | 2 | 0 | 2 | 0 | 0 | 0 |
| SCR-20 | 4 | 2 | 0 | 0 | 2 | 0 |
| SCR-21 | 6 | 2 | 0 | 2 | 2 | 0 |
| SCR-22 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-23 | 2 | 0 | 0 | 0 | 2 | 0 |
| SCR-24 | 2 | 0 | 0 | 2 | 0 | 0 |
| SCR-25 | 12 | 0 | 10 | 0 | 2 | 0 |
| SCR-26 | 12 | 2 | 4 | 2 | 4 | 0 |
| SCR-27 | 8 | 2 | 2 | 2 | 2 | 0 |
| SCR-28 | 12 | 2 | 8 | 2 | 0 | 0 |
| SCR-29 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-30 | 8 | 8 | 0 | 0 | 0 | 0 |
| SCR-31 | 18 | 0 | 18 | 0 | 0 | 0 |
| SCR-32 | 2 | 0 | 2 | 0 | 0 | 0 |
| SCR-33 | 2 | 0 | 2 | 0 | 0 | 0 |
| SCR-34 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-35 | 4 | 2 | 2 | 0 | 0 | 0 |
| SCR-36 | 2 | 0 | 2 | 0 | 0 | 0 |
| SCR-37 | 2 | 0 | 2 | 0 | 0 | 0 |
| SCR-38 | 4 | 2 | 2 | 0 | 0 | 0 |
| SCR-39 | 8 | 0 | 0 | 8 | 0 | 0 |
| SCR-40 | 8 | 4 | 2 | 2 | 0 | 0 |
| SCR-41 | 4 | 0 | 4 | 0 | 0 | 0 |
| SCR-42 | 10 | 0 | 4 | 6 | 0 | 0 |
| SCR-43 | 2 | 2 | 0 | 0 | 0 | 0 |
| SCR-44 | 12 | 10 | 2 | 0 | 0 | 0 |
| SCR-45 | 10 | 6 | 4 | 0 | 0 | 0 |
| SCR-46 | 12 | 8 | 4 | 0 | 0 | 0 |
| SCR-47 | 6 | 4 | 0 | 2 | 0 | 0 |
| SCR-48 | 8 | 6 | 2 | 0 | 0 | 0 |
| SCR-49 | 10 | 8 | 0 | 2 | 0 | 0 |
| SCR-50 | 10 | 10 | 0 | 0 | 0 | 0 |
| SCR-51 | 12 | 10 | 2 | 0 | 0 | 0 |
| SCR-52 | 10 | 8 | 0 | 2 | 0 | 0 |
| SCR-53 | 22 | 18 | 2 | 0 | 0 | 2 |
| SCR-54 | 14 | 12 | 0 | 0 | 0 | 2 |
| SCR-55 | 14 | 14 | 0 | 0 | 0 | 0 |
| SCR-56 | 14 | 8 | 6 | 0 | 0 | 0 |
| SCR-57 | 14 | 14 | 0 | 0 | 0 | 0 |
| SCR-58 | 12 | 12 | 0 | 0 | 0 | 0 |
| SCR-59 | 18 | 12 | 4 | 2 | 0 | 0 |
| (non-screen boards) | 64 | 0 | 0 | 0 | 0 | 64 |

## How to read the manifest

- `page` is relative; prefix `http://127.0.0.1:<port>`. `cookies` is the `--cookies` string. Mock persona cookie is `psl_mock_persona` (finance_lead default, pm, ceo, none, admin, pmo_lead, hr, hr_lead); scenario cookie `psl_mock_scenario`; other state cookies are named per mock (`psl_mock_docreview`, `psl_mock_worklist=board`, `psl_mock_exceptions=board`, `psl_mock_milestones`, `psl_mock_setup`, `psl_mock_session=out` for signed-out pages).
- `alt` lists a second route to the same state. Two generations of work-item fixtures exist on the mock: v7 board fixtures (`/work/W-nnnn`, persona-driven, built per board) and live-shape fixtures (integer ids such as `/work/4301`, no cookie needed). Primary is the live-shape id where one exists for that state because that is the shipped path; `alt` carries the v7 id.
- The mock keeps state in memory; between captures call `POST /__mock/reset` (the e2e suites do) or interaction states will drift.
- `width` is 1440 for `-desktop`, 390 for `-mobile`. Phone boards have no desktop twin to compare to.
- Where `page` is null and `entry_page`/`steps` are present, the board state is a dialog or post-submit view (for example every SCR-04 Start work board is a dialog over `/my-work`). Run these with a scripted pre-step, or accept them as not capturable by URL.

## Not captured (page null, no entry)

- SCR-02 (6): Finance-canvas evidence ask/supplied/returned work item: no fixture or spec found that cites these states (evidence.mjs only serves the upload). Boards: SCR-02-desktop-evidence-asked, SCR-02-desktop-evidence-supplied, SCR-02-desktop-returned, SCR-02-mobile-evidence-asked, SCR-02-mobile-evidence-supplied, SCR-02-mobile-returned
- SCR-03 (2): No fixture for a payment-exception decision found in the mock (no W/task fixture mentions it). Boards: SCR-03-desktop-payment-exception, SCR-03-mobile-payment-exception
- SCR-15 (2): Board is the WhatsApp alert (off-app message design); no route. Boards: SCR-15-desktop-whatsapp, SCR-15-mobile-whatsapp
- SCR-15 (2): Board is the email alert (off-app message design); no route. Boards: SCR-15-desktop-email, SCR-15-mobile-email
- SCR-53 (2): No quarantined-state fixture found in accounts.mjs or accounts-publish.mjs. Boards: SCR-53-desktop-quarantined, SCR-53-mobile-quarantined
- SCR-54 (2): No withdrawn-state fixture: 4205 verified offers Withdraw approval only; no post-withdraw item. Boards: SCR-54-desktop-withdrawn, SCR-54-mobile-withdrawn
- **Concept, flow, line and index boards (15)**: AGENT-concepts, J04-desktop, J04-mobile, MYWORK-queue-concepts, Main, NAV-concepts, SCR-01-empty-concepts, SCR-01-floor-concepts, SCR-03-done-concepts, SCR-04-progress-concepts, SCR-04-start-concepts, SCR-06-overview-concepts, SCR-26-team-input-concepts, UPLOAD-concepts, Main. They describe lines or options, not a built screen; there is no route to compare.
- **Concept, flow, line and index boards (5)**: DELIVERY-flow-desktop, FINANCE-moved-desktop, PMO-flow-desktop, PRESALE-flow-desktop, FINANCE-flow-desktop. They describe lines or options, not a built screen; there is no route to compare.
- **Concept, flow, line and index boards (26)**: LINE-commercial-desktop, LINE-delivery-archive-desktop, LINE-delivery-closure-desktop, LINE-delivery-go-live-desktop, LINE-delivery-handover-desktop, LINE-delivery-hypercare-desktop, LINE-delivery-release-desktop, LINE-engagement-desktop, LINE-planning-desktop, LINE-pmo-change-desktop, LINE-pmo-emergency-desktop, LINE-pmo-escalation-desktop, LINE-pmo-finance-desktop, LINE-pmo-issues-desktop, LINE-pmo-leadership-report-desktop, LINE-pmo-minutes-desktop, LINE-pmo-weekly-report-desktop, LINE-rfp-response-desktop, LINES-desktop, LINE-finance-accounts-desktop, LINE-finance-bu-desktop, LINE-finance-forecast-desktop, LINE-finance-ledger-desktop, LINE-finance-payroll-desktop, LINE-finance-ppe-desktop, LINE-finance-schedules-desktop. They describe lines or options, not a built screen; there is no route to compare.
- **Concept, flow, line and index boards (18)**: SITEMAP-desktop, STATES-desktop, STATES-mobile, a-item, a-phone, a-queue, b-item, b-phone, b-queue, c-assistant, c-item, c-phone, c-queue, d-item, d-phone, d-queue, mascot-family, mascot-poses. They describe lines or options, not a built screen; there is no route to compare.

## Biggest risks in the mapping

- SCR-39 (costing rule, 8 boards): route exists but no spec or fixture names its states; all low.
- SCR-42 readiness/ready/record, SCR-26 accepted, SCR-52 setup, SCR-59 totals-review, SCR-47 default: state chosen by label only.
- SCR-03 ceo-costing and cto-emergency use v7 decide fixtures that no spec opens; payment-exception has no fixture.
- SCR-15 email and whatsapp are off-app message designs; SCR-15 account is a guess.
- SCR-16 outcome variants: the won/lost/pending/unknown pages are mapped to the `rfp-won/lost/pending/unknown` boards; the `rfp-outcome-*` boards are the form with a choice selected (interaction).
- SCR-02 Finance-canvas evidence-asked/supplied/returned: no fixture cites them.
- Confidence "high" means the state is reachable at that URL on the mock, not that the page was seen to match the board.

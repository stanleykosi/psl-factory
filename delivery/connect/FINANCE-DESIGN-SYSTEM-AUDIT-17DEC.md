# Finance design-system audit (origin/main, code only)

Paths are under `frontend/src/` unless noted. Read from `origin/main`; nothing edited. H = high (off-system on a main path), M = medium, L = low.

## Summary

| Page / area | H | M | L | Total |
|---|---|---|---|---|
| Finance reports (reports/*, reports.css, ledger.css) | 8 | 9 | 4 | 21 |
| Month-end (month-end/*) | 0 | 2 | 2 | 4 |
| Payments list (payments/*) | 1 | 3 | 1 | 5 |
| Payment record (bank-payment/*) | 3 | 2 | 2 | 7 |
| Reminder (reminder/*) | 0 | 1 | 2 | 3 |
| Invoice station + invoice document + client delivery | 3 | 5 | 2 | 10 |
| Shared station rows (features/stations/*) used by every Finance board | 3 | 2 | 1 | 6 |
| Finance station boards (accounts, ledger, schedules, forecast, ppe, bu, payroll stations) | 2 | 6 | 4 | 12 |
| Payroll pages (payroll/*) | 1 | 3 | 1 | 5 |
| Payroll corrections (features/payroll-corrections) | 0 | 2 | 0 | 2 |
| Business-unit actions (finance/business-units) | 0 | 2 | 1 | 3 |
| Overview / revenue (overview/*, reports/Revenue.tsx) | 1 | 2 | 1 | 4 |
| Setup: accounting connection, business units, rules | 0 | 0 | 2 | 2 |
| Cross-cutting | 2 | 3 | 1 | 6 |
| **Total** | **24** | **42** | **22** | **88** |

Native date/month inputs (ignored per brief, counted only): 12 — 9 `type="date"`, 2 `type="month"`, 1 `type="datetime-local"`. Locations: features/finance/reports/Reports.tsx:53 (month), reports/FinanceReportDrawer.tsx:61 (month), reports/ActivityForm.tsx:37, reports/Revenue.tsx:18, invoice-document/ClientDelivery.tsx:112, invoice-stations/InvoiceStations.tsx:551 and :761 (through `RowInput`), forecast-stations/ForecastStations.tsx:184, :404, :413 (through `RowInput`), stations/bu/BuStations.tsx:347 (through `RowInput`), bank-payment/PaymentRecord.tsx:85 (datetime-local). Also two native `type="number"` boxes at reports/ActivityForm.tsx:40-41.

Hex colours in Finance/overview/setup CSS and TSX: none found (tokens only). No `<table>`-free violations beyond those listed below.

What is already on-system: the setup accounting connection and business-unit tabs (Panel, Table, Tag, Callout, Select, TextField), month-end task table, payments table, reminder editor, payroll upload form (FileUpload, RadioGroup, DateField time), most FileUploads. `MoneyField` is not used anywhere in Finance (see cross-cutting).

---

## Finance reports (`features/finance/reports/*`) — the biggest gap

This whole page is built on a private `.fr` stylesheet that re-skins raw elements instead of using Panel/Callout/Disclosure/Table/FactsStrip.

H
1. `reports.css:15` `.fr-source-form` has `border-left:4px solid var(--ink)` (Generate.tsx:161). Coloured/ink left-edge bar. Remove; use Panel or plain spacing.
2. `reports.css:39` `.fr .fr-notice, .fr [role=alert]` gets an amber background plus `border-left:4px` — every error `<p role="alert">` on the page (Reports.tsx:56,78,94; Generate.tsx:77,80,141,143,184; ReportReader.tsx:30,63,124; ActivityForm.tsx:46; Revenue.tsx:21,31,35; InvoiceRegister.tsx:25,91; LedgerPanel.tsx:116,141; SalesReview.tsx:91). Should be `Callout` (problem / warning / info). No side bar.
3. `reports.css:49` `.fr-chidi` has `border-left:4px solid var(--verified-strong)` (Generate.tsx:120, ReportReader.tsx:15). Agent guidance box with a green left bar. Use Callout info, or DraftCard/AgentChecklist for the agent voice.
4. `Reports.tsx:95-104` The four report tiles are `Button kind="bare"` restyled by `.fr-grid>*` as big cards (state, name, summary, "Open report →"). Hand-made buttons. Use Panel/work-list rows with one real Button each, StateTag for state.
5. `Generate.tsx:151-160` Source-input tiles are `Button kind="bare" className="fr-source"` — hand-made selectable cards; tabular "sources ready" data. Use a Table (source, version, state) with row action.
6. `ReportReader.tsx:87-91` The list of figures is a list of bare buttons with amount on the right. Tabular data — use Table (figure, section, basis, amount, evidence) with selected-row state.
7. `reports.css:31-32,42` Global `.fr button` rules restyle every Button on the page (hover fills ink, `aria-pressed` fills ink). Overrides design-system Button states. Delete and scope to the tiles' replacement.
8. `Reports.tsx:105-108` Page header "actions" are `<Link>` rows styled by `.fr .fr-actions a` (reports.css:30,32) as boxed buttons with ink hover. Use `buttonClass()` / `Button` link kinds; one primary action only.

M
9. `<details>/<summary>` hand-made instead of Disclosure (18 `<details>` in Finance, 1 Disclosure): Reports.tsx:119, Generate.tsx:169,185, ReportReader.tsx:71,80,99, ActivityForm.tsx:23,26,48, Revenue.tsx:61, SalesReview.tsx:67, LedgerPanel.tsx:35,136,162,190,212, FinanceReportDrawer.tsx:63. Styled by `.fr details` (reports.css:36-37).
10. Accordion headers drawn as bare Buttons with "+ / −" text: LedgerPanel.tsx:203-208, SalesReview.tsx:48-51, InvoiceRegister.tsx:99-101 (`.fr-books-schedule>button`, ledger.css:4). Use Disclosure or Panel with an expand control.
11. `ReportReader.tsx:54-57` + `reports.css:52-54` Review progress ("1. Draft / 2. Finance Lead review / 3. Approved workbook") is a hand-made stepper. Use StationTrack / MiniStationBar.
12. `ReportReader.tsx:64-69`, `Revenue.tsx:39-42`, `.fr-grid` (reports.css:20-28) Metric tiles drawn by a private grid. Use FactsStrip-style boxes (or a Table).
13. `ReportReader.tsx:80-82` Checks list and `:125` review history are paragraphs of `label · result`. Tabular: Table (check, result, difference, action); history as a Table (action, who, when, note).
14. `LedgerPanel.tsx:86-104` and `InvoiceRegister.tsx:57-72` Account/invoice lists are `div` grids (`.fr-account-row`, ledger.css:14) with a Select or Checkbox per row. Tabular and a choose-per-row job: use Table with a Select cell.
15. `ActivityForm.tsx:48-62`, `Revenue.tsx:61-63` Activity rows are `<details>` with a long summary line "date · service · customer · ₦ · state". Table with StateTag.
16. `ReportReader.tsx:121`, `ActivityForm.tsx:61`, `LedgerPanel.tsx:117`, `SalesReview.tsx:86`, `Generate.tsx:125,134,181` Several equal-weight buttons in one area; the real primary ("Send for review", "Confirm", "Generate draft") is sometimes secondary and sometimes `start`. Pick one primary per area.
17. `LedgerPanel.tsx:84,85,177,182` Spreadsheet jargon on screen: "pool @shared", "Notes 1–4 · row 3", "Trial Balance row 12", "columns F to K" (SalesReview.tsx:57), "column M" (:73), "Codes —" (Generate.tsx:168-170). Replace with business words; hide references.

L
18. `ReportReader.tsx:48` Header line `2026-10 / Version 3 / returned` — raw state word and slashes; use StateTag and Breadcrumb. Same pattern at Reports.tsx:49 ("Finance / Reporting") and Revenue.tsx:14 ("Leadership / Nigeria time").
19. `ReportReader.tsx:89` `{f.section} · {f.basis}` shows a raw basis code; `ReportReader.tsx:125` `h.action` is a raw action word; `Reports.tsx:112` option label `v2 · approved`.
20. `ReportReader.tsx:73` "The coordinator chose the order below" — internal term.
21. `Reports.tsx:101` "Version 2 / submitted" in tile subtitle: raw state word.

## Month-end (`features/finance/month-end/*`)

M
- `MonthEndView.tsx:39-62` + month-end.css: the count strip (DONE / WAITING / IN PROGRESS / STOPPED / CASH RECEIVED) is hand-made boxes. Use FactsStrip-style component.
- `MonthEndView.tsx:66-80` Cash-by-project is a hand-made `<ul>` of workspace + amount + basis. Tabular: Table.

L
- `MonthEndView.tsx:32,158` Back link is a plain `<a>` to /my-work ("← Finance") and the eyebrow "FINANCE / MONTH-END" is text; use Breadcrumb.
- `MonthEndView.tsx:87` `monthend-tasklink` hand-styled `<a>`; use Link.

## Payments list (`features/finance/payments/*`)

H
- `PaymentsView.tsx:113-152` Row actions are three bare `<a>` text links (Open the reminder / Record a payment / Review the payment) plus a grey `<span aria-disabled>` for unavailable ones. Hand-made buttons-as-links with no hierarchy. One primary action per row (Button/`buttonClass`), rest in Menu; unavailable = disabled Button with reason.

M
- `PaymentsView.tsx:227-258` Strip of four boxes (OWED / OVERDUE / RECEIVED THIS MONTH / DATA DATE) is hand-made (`payments__cell`).
- `PaymentsView.tsx:188-225` Phone card list duplicates the table with its own markup.
- `PaymentsView.tsx:260-277` No-access screen is a hand-built `psl-panel` + `Tag "NO ACCESS"` + link-as-button; use EmptyState/ErrorState.

L
- `PaymentsView.tsx:100` invoice number rendered with `psl-mono` link; fine as a reference, but mixes link and plain styles (`:106`).

## Payment record (`features/finance/bank-payment/*`)

H
- `PaymentRecord.tsx:97-98` `TextField type="file"` is a native file input (`bank-payment.css:6` even styles it). Use `FileUpload`.
- `PaymentRecord.tsx:91-92` Amount received / Amount to apply is a plain TextField with a regex `pattern` and "Enter the amount without commas". Use `MoneyField`.
- `PaymentRecord.tsx:85` native `datetime-local` (counted above); DateField `time` exists.

M
- `PaymentRecord.tsx:198-207` "Recent customer payments" is a column of link Buttons ("ref · ₦amount"). Tabular: Table (reference, amount, date, state).
- `PaymentRecord.tsx:44` Status ("Reversed / Awaiting verification / Verified") is a bare `<span>`; use StateTag. `:42-45` facts are bare spans/strong, not a Panel table of facts.

L
- `PaymentRecord.tsx:46-47` raw `<a target="_blank">`; use Link.
- `PaymentRecord.tsx:78-79` `role.replaceAll('_',' ')` shows a role code as "finance lead"; use the proper role name. `:147` loading is `<p role="status">` (use Loading).

## Reminder (`features/finance/reminder/*`)

M
- `ReminderView.tsx:342-361` History is an `<ol>` of text rows; Table.

L
- `reminder/model.ts:58` `MODE_LABEL` = "Manual evidence" / "Synthetic mailbox" shown at ReminderView.tsx:316 — "Synthetic mailbox" is internal; use plain wording.
- `ReminderView.tsx:161` raw `<a>` attachment link; `:421` eyebrow "FINANCE / PAYMENTS / REMINDER" text (Breadcrumb).

## Invoice station, invoice document, client delivery

H
- `InvoiceStations.tsx:484-497` + `invoice-stations.css:36-45` "How it reaches the client" is two hand-made `<button role="radio">` cards with a hand-drawn dot. Use RadioGroup choice cards.
- `InvoiceStations.tsx:973-1000` + `invoice-stations.css:60-80` Hand-rolled `<table class="inv-payments">` where Table exists (payments recorded so far).
- `InvoiceStations.tsx:1122` raw `<textarea class="psl-input inv-area">` for the void reason; use TextArea (and `PpeStations.tsx:236,424` the same).

M
- `InvoiceStations.tsx:196,211,959,996` Hand-made file card (`.inv-file`, `inv-file__link`) and `<a>` styled as `buttonClass('secondary')` for the PDF; use FileUpload row / Link / Button.
- `InvoiceStations.tsx:375-379` `<details>` for "How Chidi checked this bill" (Disclosure).
- `InvoiceStations.tsx:362` `inv-chip` hand-made tag ("30% of the fee"); use Tag.
- `invoice-stations.css:65-70` `.inv-steps` hand-made numbered "What happens" list.
- `InvoiceStations.tsx:551,761,767` Date and bank-reference rows are `RowInput` (see shared rows).

L
- `InvoiceStations.tsx:480` Tag text built in caps `APPROVED BY ${name.toUpperCase()}`.
- `invoice-document/InvoiceDocument.tsx:53` `<table>` — accepted exception (a printed page, with eslint reason); `ClientDelivery.tsx:84` shows a raw state label inline in a sentence.

## Shared station rows (`features/stations/rows.tsx`, `stations.css`) — affects every board

H
- `rows.tsx:170-172` `RowInput` is a bare `<input class="psl-input st-input">` used for everything: dates (`type="date"`), reasons, references, company, "Weeks", and amounts typed as text with `inputMode="decimal"` (WorkStations.tsx:86 "Amount, line n (a minus is a credit)", :99 "Change n in naira"). No DateField/MoneyField/TextField. 30 uses across BuStations(3), WorkStations(13), LaterStations(2), ForecastStations(7), InvoiceStations(5).
- `rows.tsx:14-24` `MoneyBox` is a second, private money input (`<input class=sl-money>`) instead of `MoneyField`; used in accounts, forecast, payroll stations and invoice station (:757).
- `rows.tsx:~235` `ChoiceGroup` is a hand-made `<button role="radio">` row (`.st-choice`, stations.css:29). 17 uses across 9 files. Use Segmented (short) or RadioGroup.

M
- `stations.css:44` `.st-why__quote` has `border-left:3px solid var(--action)` — a coloured left bar on the "Why?" quote, shown on every board. Remove.
- `rows.tsx:140-158` Why? and × are text Buttons in a private grid; fine but a private row layout replaces the design-system Table/field patterns.

L
- Station bar (`stations/StationBar.tsx`) is a private block/phone bar with an eslint-disable; Finance never uses `StationTrack`/`MiniStationBar`.

## Finance station boards

H
- `accounts-stations/AccountsStations.tsx:165-172` raw `<select>` (eslint-disabled) for "Report line for …". Use Select.
- `accounts-stations/WorkStations.tsx:86,99` (see shared) money typed in `RowInput`; plus `line-stations/common.tsx:78-110` hand-rolled `<table class="fls-table">` in `Figures` (used by ledger/ppe/schedule boards). Use Table.

M
- `schedules-stations/SchedulesStations.tsx:224` and `forecast-stations/ForecastStations.tsx:402` unstyled native `<input type="checkbox">` ("Remind", "Carry forward"). Use Checkbox.
- `schedules-stations/SchedulesStations.tsx:227` `fls-pill` "REMINDED" hand-made tag. Use Tag.
- `ppe-stations/PpeStations.tsx:236,424` raw `<textarea>`; use TextArea.
- `ledger-stations/LedgerStations.tsx:92` raw `<a class="psl-link cmp-target">` to a "check" record (`observations/{check_id}`): link target is an internal id; hide.
- `ledger-stations/LaterStations.tsx:128-129` Company and Period are free-text `RowInput` ("Period" maxLength 7 = "2026-10"); use Select + month DateField.
- `stations/bu/BuStations.tsx:25` `codeWords()` turns codes into text with underscores replaced; shows machine words ("source review").

L
- `BuStations.tsx:44,112,114,170,213,300,325` and `bu/model.ts:29` "BU" abbreviation on screen ("Publish the BU report", "BU totals", "BU reviewer", "BU publisher"). Say "business unit".
- `BuStations.tsx:109,137,186,222,265,354` hand-built caps tags (`DRAFT`, `WAITING`, `PSL TO CONFIRM · 1`); use StateTag/SampleLabel-style tags with sentence case.
- `line-stations/line-stations.css:40` `.fls-confirm` private amber box instead of Callout warning.
- `ForecastStations.tsx:416` "Weeks" as text; use a small Select/number control.

## Payroll pages (`features/finance/payroll/*`)

H
- `RequestsPage.tsx:75-82` The new-request form asks for "Period" (free text 2026-10), "Currency" (three capital letters), two free-text providers, and "Evidence number" ("the number of the evidence record") typed by hand. Period → month DateField; currency → Select; providers → Select; evidence → Select only (never ask for an id).

M
- `RequestsPage.tsx:49-59`, `RequestPage.tsx:88-100`, `Questions.tsx:63`, `NameChecks.tsx:71` Requests, uploads, questions, rows as stacked `pr-card` lists (`.pr-list`). Tabular: Table.
- `RequestsPage.tsx:86` option label `needs kind · version n` (raw kind with underscores replaced).
- `InputRows.tsx:29` `<dl class="pr-facts">` counts; use FactsStrip-style boxes.

L
- Source comments contain screen codes (SCR-09, SCR-18) — in comments only, not rendered.

## Payroll corrections (`features/payroll-corrections/*`)

M
- `payroll-corrections.css:11` `.pcorr-row.is-current { box-shadow: inset 4px 0 0 var(--waiting-ink) }` — coloured left-edge bar on the current row (Table README allows an orange edge on the current row, which conflicts with the project's no-left-bars rule; decide once).
- `PayrollCorrectionsView.tsx:67-71` Correction list is `Button kind="bare"` rows (`pcorr-row`) instead of a Table / WorkList. `DecisionPanel.tsx:126` shows `q.status.replace(/_/g,' ')`.

## Business-unit actions (`features/finance/business-units/BusinessUnitActions.tsx`)

M
- `:66` "Decide · BU reviewer" jargon. `:80` Evidence options `kind with underscores replaced · version n`.
- `:91-128` Approve is `kind=primary` for every purpose group, so several primaries in one area; only one should be primary.

L
- Withdraw approval/Return/Approve all in `wr-buttons`; fine, but ensure destructive "Withdraw" uses the Reject kind.

## Overview and revenue (`features/overview/*`, `reports/Revenue.tsx`)

H
- `reports/Revenue.tsx` (Daily revenue): `.fr-notice` / `[role=alert]` left-bar, `fr-unit` bar rows with `style={{width}}` (:54), native date input (:18); amounts via `naira()` returning "Unavailable". Same stylesheet problems as Reports.

M
- `OverviewPage.tsx:97-116` `<ol class="overview__track">` + `overview__sq` is a hand-built station track (with raw hover ring) instead of StationTrack/MiniStationBar.
- `RevenueSections.tsx:24-27,144,267,279` inline `style={{fontSize}}`, hand-made SVG chart and sparkline; acceptable but not Table/chart components; `title` attribute used for "Before: …" (use Tooltip).

L
- `overview/revenue.ts:27,38` own `naira` / `nairaShort` ("₦12M") formatter; see cross-cutting.

## Setup tabs Finance uses

L
- `setup/accounting-connection/AccountingConnection.tsx:123-130` legal links in the footer are raw `<a>` (use Link). `accounting-connection.css` `.qb-steps` hand-made numbered steps (StationTrack).
- `setup/business-units/BusinessUnitsView.tsx` clean (Panel, Select, TextField, Button). `RulesView`, `AreaRules` clean.

## Cross-cutting

H
- `MoneyField` is never used in Finance. Money entry is done five ways: `MoneyBox`, `RowInput(decimal)`, `TextField` with a regex (PaymentRecord.tsx:91), `TextField type=number` (ActivityForm.tsx:41), free-text control total (payroll/UploadForm.tsx:115).
- Native checkbox/`<select>`/`<textarea>`/file-input slips: 1 `<select>` (AccountsStations.tsx:165), 1 file input (PaymentRecord.tsx:98), 2 native checkboxes (SchedulesStations.tsx:224, ForecastStations.tsx:402), 3 `<textarea>` (PpeStations.tsx:236,424; InvoiceStations.tsx:1122).

M
- Five different `naira()` helpers with different unknown output: reports/service.ts:156 returns "Unavailable"; FinanceStation.tsx:21, laterModel.ts:62, accounts-stations/model.ts:62, invoice-stations/model.ts:48, overview/revenue.ts:27 each differ. Unknown must render as the amber Unknown tag or "PSL to confirm" everywhere; reports show "Unavailable" as plain text (ReportReader.tsx:68,90,96,98; LedgerPanel.tsx:36-39).
- Left-edge accents total: reports.css:15,39,49; stations.css:44; payroll-corrections.css:11 (5 places).
- Status/error messages as bare `<p role="alert">` / `<p role="status">`: 35 places across Finance instead of Callout / Loading.

L
- Screen "breadcrumbs" are plain strings in 4 pages (month-end, reminder, reports header, revenue) rather than Breadcrumb.

## Suggested fix order

1. Reports page: swap `.fr` raw styling for Callout, Disclosure, Table, Panel; remove 3 left bars; remove `.fr button` overrides.
2. One shared money/date/choice path: make `RowInput`/`MoneyBox`/`ChoiceGroup` wrap MoneyField/DateField/Segmented-RadioGroup (fixes ~50 call sites in one edit).
3. PaymentRecord: FileUpload + MoneyField + DateField time.
4. InvoiceStations: RadioGroup cards, Table, TextArea.
5. AccountsStations Select; two native checkboxes; three textareas.
6. Payroll request form pickers (period, currency, provider, no evidence number).
7. One `naira()` with Unknown handling.

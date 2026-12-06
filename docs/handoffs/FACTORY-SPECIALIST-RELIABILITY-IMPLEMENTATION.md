# Specialist reliability changes

## 6 December 2026 · Full Railway design check for the eight specialists and the coordinator

The Railway design worker passed all 128 main model checks, all 12 additional Finance checks and all 144 application checks. Across the 140 model checks, every planted mistake and missing record received its expected result, and every correct record was accepted.

The cases cover exact-repeat submissions, the version covered by an approval, positive and negative amounts, month-specific totals, mixed thousands and millions, and reports that contain only payroll totals. The application checks follow private uploads, reviewed drafts, approvals and delivery to a named recipient. These checks use fictional records. OpenRouter supplied the model readings. Controlled failures test how the application recovers.

[Full per-case results and earlier failures](../acceptance/evidence/specialist-full-release-design-2026-12-06.json)

The eight specialist assignments and the coordinator still cover the same 63 PMO and 45 Finance processes. The changes affect how they establish a claim, what evidence they retain, and which discrepancies reach a person.

## Follow-up on three correct records

The final Railway design run matched **100 of 100** expected results. All three formerly flagged records were accepted on all five readings each. The negative controls included changed files, an approval for the wrong version, a withdrawn approval, an incorrect net and a missing refund. The last case stayed open for the missing figure. [Case results and model receipts](../acceptance/evidence/specialist-false-alarms-design-2026-12-05.json)

| Staff question | How the Factory checks it now |
|---|---|
| Is this a repeat submission? | Intake compares both filings, including their reference, business unit, period, contents and recorded figures. A matching submission can be identified without asking someone to approve the duplicate label. A different filing obligation or changed contents still matters. |
| Was this version approved for handoff? | The reviewer reads the decision register beside the cover page. A recorded approval in a register scoped to a single handoff can establish approval of that version. The reviewer also checks for a later withdrawal or an approval restricted to a different version or action. The staff member responsible for the handoff still controls the actual decision. |
| Is the net amount correct? | For a complete pair of entries on a common basis, the Factory checks the arithmetic itself. It cites the detail and the claimed total. A signature is relevant when the record also claims someone signed off. Missing amounts, extra qualifications and mixed scales keep the reading open to interpretation. |

These source comparisons use the same checks for workflow records and uploaded files. The model chooses citations from the available lines in short comparisons. For a simple register extract, code also compares the filing identifiers and figures or the handoff version and decision. An extra qualification or a later entry takes the document out of this shortcut. Staff can read the cited originals behind the finding. The permanent examples include separate business units with identical file contents, a missing original, a withdrawn approval, a cover without a decision, and a correct sum accompanied by a false claim of Finance sign-off.

## What Railway design caught

Using the configured OpenRouter model, the Railway design worker scored **57/59** and **58/59** on two runs of the same examples. All eight readers caught their planted workflow error both times. In the original review seven of eight did so. Every incorrect or genuinely unknown example stayed out of the supported category. The coordinator and its assigned readers also checked two complete examples together. In the six additional Finance examples held out of prompt tuning, both runs scored **6/6**. [Per-case results and provider receipts](../acceptance/evidence/specialist-reliability-design-2026-12-05.json)

| Reader | Mistake caught in both runs |
|---|---|
| Intake | An export retained its reference while the file fingerprint and amount changed. Calling it an exact duplicate would discard a changed submission. |
| Evidence | A milestone was described as confirmed complete using an unsigned estimate of future work. |
| Investigation | One bank payment of ₦450 appeared twice in the ledger, with no reversal. |
| Planning | A release was promised for 16 December although required client testing was scheduled to finish on 19 December. |
| Finance | A control total showed 140 instead of 100 for 120 less a refund of 20, in thousands. Chidi also kept a mixed-unit result of −₦1,750,000 separate from the number printed on the file. |
| Reporting | A leadership update described an issue as resolved after the latest issue record said it had reopened. |
| Controls | The cover page claimed version 3 was approved while the only approval covered version 2. |
| Quality | The draft promised 90 days of support where the contract allowed 30. |

Three clean examples were held on one of the two runs. Intake wanted another decision for a genuinely repeated export. Controls overlooked a recorded approval for the correct version. Finance calculated 180 less 30 correctly and then requested a signature because it interpreted “signed net” as a signed document. The other run accepted each one. Assessing everyday accuracy will require independently labelled examples from PSL's own work.

One payroll expectation from the early test run was corrected. The claim was that individual pay **could be reported from aggregate totals**. The source explicitly restricted the report to aggregate totals. That claim is contradicted, while the individual’s pay remains unknown.

The full Railway database and workflow run exercised **94 checks**. It found one further problem. A07’s weekly reading returned a citation that the Factory could not verify, and the Factory held the reading before approval. Weekly specialists now receive a response form that lists the actual source lines and permitted fact references. The Factory checks the returned values again. This uses the same model, privacy setting and per-call allowance. The original failed result stays in the evidence alongside the follow-up runs. [OpenRouter’s structured output contract](https://openrouter.ai/docs/guides/features/structured-outputs)

**93 of the 94 passed on that run.** The weekly check subsequently passed in independent runs. The final hosted follow-up passed **22/22**, including the real private uploads, weekly reading, required approval and recipient download, permission checks, Finance file return and signed source validation. Checks that exercised the real OpenRouter model and private store are identified in the evidence. The other workflow checks used test providers and actual Factory services and PostgreSQL. The design image build separately passed its ten source checks. [Design API](https://psl-design-web-design-acceptance.up.railway.app/api/v1/openapi.json)

## What staff can expect

| Who | What changed |
|---|---|
| Intake and Evidence | Intake checks whether a resubmission is a correction or a duplicate. Evidence identifies the current source behind the claim. A quote expressed as text is accepted only when its location and wording can be verified. |
| Investigation and Finance | Investigation distinguishes a proven cause from a possible explanation. Finance compares signed values, currency, scale and period. The calculation uses the printed numbers. A clear mismatch in an explicitly complete pair of signed entries stays open even if the model would clear it. |
| Planning and Controls | Planning checks dates and dependencies. Controls checks which version and action the decision covers. A promised date, approval and proof of delivery are distinct pieces of evidence. |
| Reporting and Quality | Reporting uses the latest authorised position for the audience. Quality rates the business claim against independent evidence. The prompt distinguishes an explicit contradiction from a missing record and separates useful follow-up from a blocking gap. |
| Coordinator | It compares the interpretations with their evidence and can return more than five findings. Where the inputs state a complete signed reconciliation, readers share the Factory’s calculation. Human approval and receipt checks remain in the owning workflow. |

## Finance and file handling

Inspecting the actual Finance replies exposed another problem after the numbers passed. Chidi could describe a mismatch in a note even when the independently calculated figures matched. The readable-file review now uses the Factory’s comparison for arithmetic and keeps original model observations in the audit record. The API labels the original reconciliation as matching, different or unconfirmed. An uncertain period, a missing amount or a question about account classification can still reach Finance. On a file with comparative months, the reader checks the selected column and flags recognisable omitted detail lines.

All **12 of 12** further Finance document readings on the Railway design worker met the expected amount and comparison. One example printed **−₦1,500,000** against **−₦1,600,000** of detail. Both runs flagged the **₦100,000 difference**. Another printed **−₦1,750,000** and both runs confirmed it matched. A missing amount stayed blank in both runs. A file with two monthly control totals kept the selected figures and asked Finance to confirm the comparison.

For scanned PDFs the Factory can confirm that a cited page exists. Finance still checks the image and approves the reading. A clean scan can be confirmed through the ordinary review. If staff return it, the whole reading and the original file stay in its history. The source comparison on older readings without recorded verification is shown as unconfirmed.

Chidi reads numbered document sections and proposes the printed figures. On readable files, the Factory checks amounts and signs against a source line or spreadsheet cell before presenting a draft. A unique printed control total is retained independently of the model’s calculation. Mixed scales are converted before the comparison. A printed net is excluded from detail rows. A scanned PDF still needs visual reading and Finance confirmation. Its page references are checked against the original page count.

The specialist upload reader accepts larger Word and Excel files and readable PowerPoint slides. Workbook text includes the sheet title and cell addresses. General reviews record the number of source lines examined. A definite provider refusal on an upload gets one further request with the same model and privacy settings. An interrupted or unverified review stays held.

The private Finance API exposes upload, reading, return, retry, approval and management-accounts handoff under `/api/v1/projects/{project}/finance-readings`. It uses the project’s existing Finance permissions. The separate trial-balance CSV intake remains available. The response distinguishes the original printed total, its unit and location, the calculated total in full currency units, issues and the Finance reviewer.

## Retrieval and memory

The staff register ranks exact record references and numbers first. It then searches authorised text using PostgreSQL, including common business terms. Planning searches the full permitted source and returns a relevant excerpt. A newer version of the same planning source displaces the older one. Specialist memory takes its six results after checking access and currency. Payroll recipient chat does not include earlier conversations. In ordinary chat an earlier answer can be reused only against the same evidence, with current citations. When evidence changes, the worker can carry over a link to a still-current source without sending the old answer.

## Repeating the checks

The separate [Finance check set](../../fixtures/finance-reliability-holdout.json) covers credit notes, distinct billable events, an uncertain collection date, a reversed payment, approved allocations and a missing exchange rate. It was written after the prompt revisions. Run the replay with `--reserve --repeat 2` to see how the same instructions handle additional records. These examples and their labels are engineering test data. PSL can add anonymised, previously unseen cases as staff encounter them.

The original A05 failures returned HTTP 404 on six attempts. Both files later worked on a fresh request using the original instructions. The original refusal remains unexplained. The design test now exercises an actual private upload, verifies the stored file hash and checks the reading produced by each Finance route. A separate test injects a refusal and verifies the single retry.

Reviewed specialist readings carry the prompt version, source identity and the available provider receipt, model, token use, cost and duration. An older reading stays in the audit history. A new reading must match the active prompt protocol to enter shared memory.

The [fictional test set](../../fixtures/specialist-reliability.json) includes all eight roles, two coordinator handoffs and Finance cases covering signed totals, scale, missing amounts, currencies, receivables, payroll scope, usage, revisions, forecasts, allocations and zero. Additional Finance cases explicitly label the draft claim and its independent source. The original paired workflow, upload and follow-up examples retain their original business wording.

Use [the model replay](../../scripts/check-specialist-models.py) to compare actual responses with the expected verdicts. It can also run selected case IDs. [The PostgreSQL checks](../../scripts/check-specialist-workflows.py) exercise native services, held reviews, access, approval and receipts in a uniquely named temporary database. The design worker can run the explicit live-provider tests with a separate test prefix in private storage. Its standard worker continues serving other jobs. The published evidence distinguishes an answered call, a held reading, a wrong verdict and a completed workflow.

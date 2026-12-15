# Connecting PSL’s QuickBooks company

Open **Setup → Accounting connection** as a confirmed PSL organisation Admin. This page shows the target environment, the end of the company ID, the redirect URI and the `psl-oauth` Finance invoice-read binding. A Finance Lead can use authorised Finance workflows. Managing company consent requires the Admin role.

Register the displayed redirect URI in the matching Intuit app environment. Use the QuickBooks Online Accounting scope. The public Connect/Reconnect and Disconnect pages link to Setup. The separate redirect URI is the address Intuit sends the Admin back to after consent.

| Railway API setting | Value |
|---|---|
| `PSL_QBO_ENVIRONMENT` | `sandbox` on design-acceptance, `production` on production |
| `PSL_QBO_TENANT` | The organisation home (`psl-qa` on acceptance, `psl` on production) |
| `PSL_QBO_REDIRECT_URI` | The exact trusted frontend origin followed by `/api/v1/integrations/quickbooks/callback` |
| `PSL_QBO_CLIENT_ID` and `PSL_QBO_CLIENT_SECRET` | The Intuit app credentials for that environment |
| `PSL_QBO_REALM_ID` | The numeric ID of the QuickBooks company PSL authorises |

The API and worker must receive the same settings for their environment and share the Django signing secret used to derive the token encryption key. When rotating that secret, retain the old key in Django’s secret-key fallbacks until existing grants have refreshed or been reconnected. Keep sandbox and production credentials separate.

Choose **Connect to QuickBooks**, sign in at Intuit with a QuickBooks company administrator account, and approve PSL’s company. Setup displays **Connected** only after Intuit exchanges the code and a company-information read succeeds in the pinned realm. Normal invoice reads still require the existing Finance authority and an exact invoice ID. Tokens are encrypted in PostgreSQL. A refresh replaces the token pair under a row lock.

**Disconnect** pauses new reads before revocation. **Retry disconnect** retries the provider revocation while reads stay paused. If consent or a refresh grant expires, return to Setup and reconnect. After a lost exchange or an unavailable original encryption key, an Intuit company administrator can also revoke the app in QuickBooks under **My Apps**.

## Finance reports

The production API and its worker need the same company configuration and encryption key. Keep grants in their own environment. The Finance Lead starts a period in the organisation workspace. The read-only worker checks the organisation, company, effective grant and actor again before saving a response. The registered accounting connection is also used for the separate exact invoice read.

The report reader requests the chart including inactive accounts, dated trial balances, monthly profit and loss, the balance sheet, cash flow, ageing and narrowly scoped journal or supporting counts. It checks dates, naira amounts and the accounting basis where reported. Missing or ambiguous figures stay unconfirmed. A provider mismatch holds the affected confirmation. It never creates invoices, journals, payments or refunds in the company books.

A lead can index the original April management workbook from the report. The index has 166 salted account comparisons and the file fingerprint. It stores no customer names or historical workbook copy. Only an exact, unique account number can propose a report row. Use **Refresh books** after posting a correction or reconnecting. Review the account decisions again if the evidence changes. A disconnect leaves prior reviewed source versions in the Finance history.

### Checking customer balances

A closed receivables run can also read the general ledger for eligible non-bank accounts with both opening and closing controls. The request selects the transaction date, signed amount and running balance. The reader checks the period, accounting basis, currency, column identities, opening amount, each change and the independent closing balance. Missing sections and duplicate account sections do not verify an empty month.

The worker reuses the balanced journal pages already read for the month. For an unmatched debt entry it can flag an equal amount on the opposite income or bank side of that journal. Every observed journal movement for the account must be covered by the independent statement. Missing, contradictory or excessive evidence withholds these pointers. No additional journal request is required.

The saved comparison uses grant-specific keyed marks for each date and amount. The draft compares only accounts confirmed by Finance. If any selected account has incomplete detail, the draft withholds the movement comparison. The existing balance checks still apply. No comparison codes, raw ledger rows or account names are added to the explanation or generated workbook. Use the private report and original statements to investigate.

### Sales evidence and corrections

The company reader checks year-to-date journal income against each signed monthly income account. Every page must match the count, every journal must balance and each eligible posting must be identifiable. A missing reference, capacity limit or difference holds only the optional sales worksheet. The existing independent totals and separate file intake remain available. A different invoice source must never be inferred from a deposit or a journal description.

The Finance Lead can request a private sales sheet for company or unit reports. A fresh, bounded check is required to include optional descriptions. That private download uses a no-store response. The saved evidence contains reviewed rows, the source fingerprint, the journal and line reference and the decision. It excludes the optional descriptions and the raw returned file. The model receives source coverage for preparation. Never put production rows in chat prompts, examples or test fixtures.

For a signed version the readiness response exposes `corrects` only to the authorised Finance Lead. Pass that exact string to a source confirmation or coordination request. A refresh against the signed edition reads only. A second request on changed sources prepares the corrected draft. Other users, outdated targets and edited submissions cannot use this route to inherit a signature. See [Finance generation](../lines/FINANCE-GENERATION.md) for the operator steps.

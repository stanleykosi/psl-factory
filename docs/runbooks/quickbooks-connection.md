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

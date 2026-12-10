# Guide part 2 — Set up PSL's costing rule

**Where:** http://localhost:3002 → **Setup → Costing rule** (PSL's home workspace, "psl" at the top).
**Who:** you (admin) enter the rate card; Temisan (Finance Lead) enters the examples; Kosisochukwu (PMO Lead) and
Temisan confirm; you switch it on for PSL.

## Before you start

1. Kosisochukwu and Temisan have **joined** (opened their links, set passwords). If not, Setup → Staff accounts →
   *Get a new link* and send it again.
2. **Setup → Who does what** names Kosisochukwu as **PMO Lead** and Temisan as **Finance**, and it is **switched on**
   in Setup → Rules (Mark reviewed → Put in force). The confirmations below check these names.
3. Have a **decision proof** ready: a short PDF or Word document recording that PSL approved this rate card (for
   example a memo or email from management with the June 2026 rates).

## Step 1 — Rate card (you)

Click **Save the rate card** area → **Rate card**, then fill in:

| Field | What to enter (from "PMO - Costing Template.xlsx", June 2026) |
|---|---|
| Roles and monthly rates | PM / BA 1,200,000 · Senior Developer 2,700,000 · Developer 2,000,000 · Website Developer 1,200,000 · Senior UI/UX 1,500,000 · UI/UX 1,000,000 · Senior QA Tester 1,100,000 · QA Tester 1,000,000 · Security Engineer 1,600,000 · Infrastructure Engineer 1,500,000 · SharePoint Engineer 4,375,000 |
| Working days in a month | 20 |
| Standard margin (%) | 20 |
| Baseline margin (%) | 15 |
| Minimum margin, the floor (%) | 10 |
| Currency | NGN |
| Rule owner / Owner's role | Kosisochukwu Alimba / **PMO Lead** |
| Price-check owner / role | Temisan Agbeyegbe / **Finance** |

Attach the decision proof and **Save the rate card**.

## Step 2 — Price-check examples (Temisan)

Temisan signs in, opens **Setup → Costing rule → Price-check examples**, and enters two worked examples:

- **Normal example** — the spreadsheet's Sheet 2: days PM / BA 100, Developer 82, UI/UX 25, QA Tester 30,
  Infrastructure Engineer 5; expected **cost ₦17,325,000**, **standard ₦20,790,000**, **baseline ₦19,923,750**,
  **floor ₦19,057,500**.
- **Example with an unknown value** — any small example where one value is left unknown (e.g. QA Tester days). The
  platform must show it as *held*, never as zero.

**Save the examples.** The screen shows calculated next to expected; they must match.

## Step 3 — Confirmations

- **Kosisochukwu** confirms the **rule** (Confirmations → Confirm).
- **Temisan** confirms the **price check** (Confirmations → Confirm).

Each sees only their own button. Either can *dispute* instead, with a reason.

## Step 4 — Use for the organisation (you)

When both are confirmed, **Use for the organisation** → attach the decision proof → confirm. From now on **every new
project** (e.g. every logged RFP) is costed with this rule. Projects created earlier are not changed.

## If something blocks

- *"Not named for this role yet"* next to a person → Step "Before you start" 2 isn't switched on yet.
- A confirm button missing → that person isn't the named owner, or the other step isn't done yet.
- Tell me the exact words on screen; I'll fix it.

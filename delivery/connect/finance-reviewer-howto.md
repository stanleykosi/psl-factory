# A second Finance person in the demo, and Ada assigning Finance reviews

Decision of 2 December 2026. Branch `fix/finance-reviewer` (see its PR). Demo tenant only; nothing here creates an account or a password for you.

## 1. Ada invites a Finance team member

Ada is the lead of the **Finance** team on **Lagoon Health · patient app** (that is where her team lives). Only she can invite members of that team.

- Today the invitation is made through the API (the app has no invite screen yet): `GET /api/v1/setup/<Lagoon id>/invitations?team_id=<Finance team id>` returns `revision`, `authority_id` and `membership_id`; then `POST` to the same path with `{revision, name, username, email, authority_id, membership_id, role: "finance-lead", mode: "member", team_id, preceding_id: null}`.
- The answer holds a `join_url` ending in `/staff/join/#…`. Open that path on the app's own address (the app's join page, SCR-17) in a private window.

## 2. The member accepts

- The join page shows the workspace (Lagoon), the role (Finance) and "Team member · Finance" before acceptance.
- Choose the password yourself on that page. Then sign in with the email.
- What they get: a Finance **team member** place on **Lagoon only** (Finance records on Lagoon, through the Finance department's reads). On every other project they see nothing, except the one review Ada assigns them.

## 3. Name them as a demo Finance reviewer (one command, before starting any Finance line)

A review checks the project's configured decision route, which names people. Run on the backend, against the demo database:

`python manage.py demo_finance_reviewer` (or `seed_demo_lines`, which runs the same step)

It adds every current member of Ada's team, as **synthetic demo data (D-216)**, to the Finance role and the schedule and fixed asset review rules on Lagoon and on the "PSL Finance ·" projects that have a schedule, fixed asset or accounting review rule, and lets those lines accept demo evidence up to a month old. Adding a person changes the role assignment, which makes earlier approvals on that project out of date by design, so the step records the same synthetic approvals again. It leaves alone any project where one of these lines is already running. **Run it before Ada starts the lines.** If you change it after a start form has been read, starting refuses ("rebuild the exact Finance preview").

## 4. Ada starts the lines and assigns each review

Start the lines as Ada (Start work), on these projects:

| Review | Line | Project |
| --- | --- | --- |
| Income schedule | Income detail and schedule inventory | PSL Finance · fixed asset schedule, November |
| Fixed asset schedule | Asset schedule and reviewed accounting note | PSL Finance · fixed asset schedule, November |
| Management accounts | Accounting preparation and reviewed reports | PSL Finance · management accounts, November |
| Milestone invoice | Lagoon completion invoice | Lagoon Health · patient app |

Each stops at its review. To assign (API today; no screen yet):

- `GET /api/v1/setup/<project id>/finance-reviews` lists the open Finance reviews on that project (kind, `work_id`, `target_id`, who prepared it, who has it) and the members of Ada's team she may choose.
- `POST` the same path with `{membership_id, kind, target_id, work_id, expected: <revision>}`. `kind` is `schedule`, `ppe`, `invoice` or `accounting`; use the `target_id` and `work_id` from the list.

Rules: only a current member of Ada's own Finance team; never Ada herself; never the person who prepared the item. A PMO Lead, an HR lead or a team member cannot assign. The invoice that stopped with "needs governance review" because no Finance reviewer was eligible starts moving again as soon as Ada assigns one (it rechecks its routing itself).

## 5. What the reviewer sees

- `GET /api/v1/role-dashboard`: the review under **decisions** (Ada sees it under her team's decisions).
- `GET /api/v1/role-work/<id>`: the review packet (title, sections, the verdicts they may give).
- `POST /api/v1/role-work/<id>/decision` with `{verdict, note, expected, case_expected, token}` from that read.
- The decision stays with them, under the review's own rules. Ada cannot decide what she assigned.

There is no app screen for steps 1, 4 and 5 yet. The Next.js app reads `role-dashboard` only for the role words in the top bar. A small screen would be needed for Ada's "assign a Finance reviewer" and the reviewer's decision. That is your call.

## What happened on a copy of the demo (psl_demo6 copy, rolled back)

The member was invited by Ada and accepted; the command above named them; Ada started the four lines and assigned each review; the member decided each through the API.

- Income schedule: the member approved; the line is **verified**.
- Fixed asset schedule: the member approved; the line is **verified**.
- Management accounts: the member approved; the line then stops at publishing: "Ada Okafor does not hold the permission publish (finance)". That is the report publisher setting, not the review.
- Lagoon invoice (2,750,000 NGN): Ada's assignment released the reviewer hold, and the member approved. The line then waits for "Explicit obligation identity binding required before issuance". That is invoice issuing, not the review.
- In every case Ada could not assign herself.

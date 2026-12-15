# Night plan, 15–16 Dec: Finance lines end to end on local

Design engineer is asleep. Wakes, deploys main to production, then we test on production.

1. Finish the three Finance gap-fix builds (Cash forecast + Schedules, Management accounts, Ledger). Merge each on green.
2. Local end-to-end test of every Finance line on a fresh local stack built from main:
   - fresh database on the local PG16 cluster (port 55433), migrated from zero, Finance demo seeds;
   - backend + frontend run locally; test accounts are local test users created for this run (recorded in the run notes, never real passwords);
   - each line from intake through Chidi's work, the human decisions (approve / return / rework), to the verified output and its downstream receipt;
   - findings logged as why / where / what in delivery/connect/LIVE-TEST-FINDINGS-FINANCE-15DEC.md.
3. Fix what the test finds (fix groups, max 3 builders), merge on green, re-test.
4. Morning report: what passed, what was fixed, what waits on PSL or the design engineer.

Held for the design engineer: business rules, approvers, amounts, the ledger screenshot question, the project-to-business-unit question, production deploys.

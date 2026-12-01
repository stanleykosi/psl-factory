# Lean builder brief (D-209/D-210, 29 Nov push)

You build one feature, connecting an approved screen to the live Django API. No review agents follow; the coordinator merges after GitHub's frontend-checks pass. Build it right the first time.

Read first:
- The feature's `spec.md` in `/Users/Hunchoo/psl-factory-main/delivery/features/<F>/` (the contract; follow its acceptance criteria).
- `/Users/Hunchoo/psl-factory/delivery/builder-checklist.md`.
- The connection map for your screens in `/Users/Hunchoo/psl-factory-main/delivery/connect/screens-*.md` and open answers in `backend-answers*.md`.
- The live backend code in your worktree (`apps/`), which is the real contract when the spec and code differ. Say so in build.md.
- Recently merged features use the same patterns: e.g. `frontend/src/features/delivery-closure/`, `frontend/src/features/change-request/`, `frontend/mock/closure-live.mjs`.

Rules:
- Run every command from your worktree's `frontend/`. No `npm ci` (node_modules is already there).
- Live work item lines register in `frontend/src/features/workspace/lines/index.ts` with ONE import line added at the end of the import block. Mock files go in `frontend/mock/<name>.mjs`, registered in `mock/server.mjs`, and listed on ONE line in `tests/next-config.test.ts`'s allow-list. Pick mock work ids in your assigned id range only.
- Writes: one request per press, no auto-retry, a lost answer locks with "We couldn't confirm that this happened. Check the page before trying again.", success is said only from the re-read, unknown reads "Unknown" never 0, a 403 never shows the server's reason. Reuse `useWorkCommand`/`useScopedWriteLock`/`makeCommand` where they fit.
- Never invent business rules, approvers or amounts. If something the spec needs is not served by the backend, draw the control disabled with a plain reason, and list it under "Held" in build.md. Do not edit backend code.
- Guard tests ban some board strings in `src`; write tag text in normal case (CSS capitalises).
- Optional live check: run your own Django from the worktree root on your Django port against database `psl` (see `/Users/Hunchoo/psl-factory-main/delivery/connect/LANES.md` line 16 for the env). Never touch any `psl_demo*` database. Stop every process you start, by PID.
- Do NOT run the fidelity tool or `delivery/checks.sh`. Do run: `npx tsc --noEmit`, `npx eslint . --max-warnings 0`, the related vitest files plus `tests/next-config.test.ts tests/mock-contract* tests/line-adapter* tests/live-work-item*` if they exist, and a Playwright spec for your screen at 1440 and 390 on your ports. Then run the WHOLE vitest suite once at the end (`npx vitest run`): old guard tests (e.g. `no-success-callouts`, "no board string is written in src" tests for v7 screens) scan all of `src` and fail CI if your new files use board words or a success Callout. Fix by using `useToastWhen` for an action result (D-151), and by narrowing the old guard to skip your feature folder with a one-line comment. A timing flake that passes alone is fine; say so.
- Commit with a plain message (no Co-Authored-By, no AI footer). Push with `git push origin HEAD:refs/heads/<your branch>`. End clean and pushed.
- Write `round-1/build.md` in the records folder (`/Users/Hunchoo/psl-factory-main/delivery/features/<F>/round-1/build.md`, NOT in the worktree), starting with `STATUS: READY`, `COMMIT: <sha>`, `BUILDER: builder`, `LANE: full`, then: what works, what is held and why, tests run.
- Your final report: short, plain words — sha, what works, what is held, tests run.

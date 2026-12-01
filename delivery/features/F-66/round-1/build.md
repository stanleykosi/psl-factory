STATUS: READY
COMMIT: 0c886054
BUILDER: builder
LANE: full

## What works
`/assistant` and `/assistant/[conversationId]` now run on the live 1.24.0 API (branch `fe-connect-1-assistant-live`, worktree `lane-f66`).
- List: title, agent, scope word, "Updated <WAT>", status badge from `last_status` (`queued`/`running` Working, `answered` Answered, `held`/`source_changed` Can't answer, null "No questions yet", anything else no badge), "As of … · n conversations loaded". A body with no `items` is a load error with Retry.
- New conversation (drawer on desktop, sheet on phone): agent, project (from `GET /projects`, or preselected by `/assistant?project=<case id>`), "Whole department" switch (sends `scope: department` with the chosen project as anchor). One request per press, key reused on a retry of the same choice, 403 words differ for department.
- Thread: question then answer per message; cards for working (Waiting to start / Started <time>), answered (plain text, source chips, "Answered <time>", "<n> images attached"), draft, held, source changed, other/empty (fixed words; `held` never shows `answer`). Polling 3 s x5 then 10 s, stops on settle, leave, hidden tab, 401/403/404, and after 5 minutes shows "Still working. Reload to check again." with Reload.
- Asking: composer with source picker (max 5, labels shown, keys sent), question suggestion chips (fill only), images (max 3, 5 MB, uploaded to the conversation's case at pick, chips with local thumbnails, 4th/oversize blocked before any request, send waits for uploads), 4000-character count. "Sending…" then the working card. Lost answer: the message id equals the idempotency key, so the re-read finds it; if not found the text stays and the same key is reused.
- "The assistant isn't set up yet." is shown plainly (not as an error, text kept) when the server refuses with the "configured model" 422 (`apps/agents/assistant.py` line 421). No key or env name is in code, mocks, tests or logs. No Django call to OpenRouter was made.
- Draft: planning/v1 and pmo-finance/v1 forms (reference, source choices by label with Show more, mode, due date), Save draft, Start work only for a saved, unchanged form and with the exact saved `draft_version`; 409 locks with Reload; started state links `/work/<id>` and is said only after the draft is read again. Other lines: "This draft can't be edited here." No assistant text, title or source label enables or fills anything.
- Pass to <agent> (only the other agents in `/me`), on a message with `transfer_url`.

## Held and live-code differences (live code is the contract)
- `GET …/draft-options`: the live code gives `source_options_url` non-null for pmo-finance/v1 (and rfp-response) and no `fields`, so the invoice draft reads its choices from `GET /projects/{case}/intake-sources?line=pmo-finance/v1&field=…` (four fields: handoff, coverage, preparation, invoice). The spec said intake-sources only when the url is null. Planning uses draft-options `fields`/`field`.
- `transfer_url` in the live code is only set after a transfer has already been made (it is the target thread's Django path); a first transfer's action is not served by the API. "Pass to <agent>" follows the spec (shown when `transfer_url` is non-null) but in practice appears only after a pass. Backend question: serve a "can transfer" marker. Listed as held on the real data.
- `commercial/v1` and `rfp-response/v1` drafts are served by the API but the spec limits the screen to planning and pmo-finance: they show the "can't be edited here" note.
- Start for pmo-finance sends exactly the saved values; `background` is not sent (server default).
- Image previews of sent messages: not served ("<n> images attached" only, as the spec says).
- "Drafted" in the list: not derivable (as the spec says).
- Speech input is unchanged (held microphone).

## Changes outside `src/features/assistant`
- `mock/assistant-live.mjs` (new, ids 9600 to 9699 / UUIDs ending 96nn); `mock/server.mjs` routes `/api/v1/assistant/*`, the intake-sources read and `POST /cases/{case}/files` for a case the mock knows to it, unless the cookie `psl_mock_assistant=v7` is sent (the v7 suites send it: assistant-mock, ceo-mock, hr-mock, demo-mock, mock-contract helpers). `tests/next-config.test.ts`: allow-list lines for `assistant-live.mjs`, `assistant-live.test.tsx` and `features/assistant/Thread.tsx` (it reads a source's `django_url` to map a same-origin path to a route).
- Removed v7 assistant tests that no longer apply: `tests/assistant.test.tsx`, `tests/assistant-send.test.tsx`, `tests/conversation-list-merge.test.tsx`, `e2e/assistant.spec.ts`. `tests/assistant-bridge.ts` and `mock/assistant.mjs` stay (other suites use them). e2e specs that visited the old assistant (`hr`, `ceo`, `demo`, `text-focus`) now use the live mock or were dropped (the demo's assistant run).
- No shared component, client, errors or shell file was edited.

## Tests run
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean. `npx next build`: passes.
- New: `tests/assistant-model.test.ts` (badge and message status tables, `internalHref` family: absolute, `//`, backslash, scripted, spaces, query, hash, dot segments, encoded dots, non-digits, null), `tests/assistant-live.test.tsx` (40 tests through the live mock handler: list, new conversation, thread cards, plain-text answers, 403/404 with no repeat reads, fake-timer polling counts and 5-minute stop, asking, source limits, 4000 limit, uploads, lost answers and key reuse, not-set-up, transfer, draft save/start/409/lost answer/unknown line).
- Related and guard suites: next-config, mock-contract, assistant-mock, ceo-mock, hr-mock, demo-mock, delivery-release-live pass. Whole suite `npx vitest run`: first run 32 failures, all from the v7 mock tests now sharing the routes (fixed with the `psl_mock_assistant=v7` cookie) plus the next-config allow-list; one `delivery-release-live` 4807 failure under load passed alone and on re-run (timing flake). Second full run: 5628 passed, 1 failed (`rfp-submission` phone AC 20, a timing flake under load; it passes alone, 49/49).
- Playwright (system Chrome, temp config outside the repo, dev server on 4810, mock 4811): `e2e/assistant-live.spec.ts`, 6 tests at 1440 and 390, all pass, with axe (wcag2a/aa, 21, 22aa) and no sideways scroll.
- Servers started were stopped by PID. Fidelity tool and `checks.sh` not run (per brief).

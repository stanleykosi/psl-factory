# A01 · Tola does the PM's work from conversation: four concepts

Same scenario on every board (log a bid from Lagos Metro Pharmacies; confirm and done; Camala Chelsea refused on a price she cannot approve). Files in `project/`: `A01-concept-{a-chat-cards,b-live-station,c-checklist,d-task-sheet}-desktop.dc.html` and `A01-concept-{a,b,c,d}-phone.dc.html` (confirm moment only). Sample data throughout. The Tola avatar uses the canvas blob path, so it shows as an empty circle when opened from disk.

## A · Chat with action cards
- Thesis: one thread; Tola's replies carry small cards (what it read, confirm, done).
- Best at: familiar, nothing new to learn; reuses the current assistant thread and composer.
- Tradeoff: the confirm card scrolls away and long jobs are hard to find again.
- Draws on: `c-assistant.dc.html`, assistant `Thread.tsx` / `ComposerBar.tsx`, draft card pattern, L-line Why? rows.

## B · Chat + live station
- Thesis: chat on one side, the real station filling live on the other; confirm button lives on the station.
- Best at: the PM sees exactly what will be recorded in the product's own station; the station is the confirm.
- Tradeoff: two things to watch; on a phone they become tabs and the PM must switch to confirm.
- Draws on: `STATION-f-desktop`, `STATION-f-approve-desktop`, L01 bid-read rows, STATIONS-SPEC.

## C · Checklist conversation
- Thesis: the job's checklist is pinned above the thread and ticks as the PM answers; one confirmation at the end.
- Best at: showing at a glance what is missing and what is left; fits jobs with a known list.
- Tradeoff: rigid; free-form questions and jobs without a fixed list fit badly.
- Draws on: station row from the station boards, L13 readiness checklist idea, done/your-turn chips.

## D · Task sheet
- Thesis: ask in one command box; the job opens as a focused sheet Tola fills step by step, conversation underneath.
- Best at: focus and a clear receipt; the sheet becomes the done state with the next job.
- Tradeoff: two surfaces to learn, and a sheet is heavy for quick questions.
- Draws on: station pages, c-assistant composer and agent chips, Costing "Tola has done the work" pattern.

## Recommendation
B, with C's pinned checklist as the thread's header on the chat side. The station boards already are the spec for what is recorded, so showing the real station fill in beside the chat keeps one source of truth, keeps the confirm button where the rules are enforced, and makes refusals easy to see (a view-only station). A is the cheapest to build and the fallback on phones.

# Station redesign: lines 11–18 — build to the boards, then test every screen live

**For:** the backend engineer and his agent.
**Why:** every PM line now has station boards, desktop and phone, drawn the way Costing works. Each line is rebuilt to look and work like its boards, then tested live, screen by screen, before we call it done. This note is how we test, so your lines are checked the same way as lines 1–10.
**Where this comes from:** the design engineer's live testing of Costing, then lines 1–10 (8–10 Dec 2026). It follows [LINE-REVIEW-PLAYBOOK.md](../../docs/lines/LINE-REVIEW-PLAYBOOK.md); that playbook's rules still apply.

## The split

| Lines | Owner |
|---|---|
| 1–10 | Design engineer + her agent |
| 11–18 | Backend engineer + his agent |

| Line | Boards (`design/canvas/pm-lines/project/`) | Where it is |
|---|---|---|
| 11 Leadership report | `L11-leadership-*` | Built to the boards and live (#314). Not tested yet. |
| 12 Emergency production fix | `L12-emergency-*` | Built, PR #316 open. |
| 13 Release decision | `L13-release-*` | Being built; its PR will be left open for you. |
| 14 Go-live | `L14-golive-*` | Not started. |
| 15 Hypercare | `L15-hypercare-*` | Not started. |
| 16 Handover | `L16-handover-*` | Not started. |
| 17 Archive | `L17-archive-*` | Not started. |
| 18 Closure | `L18-closure-*` | Not started. |

The boards are on the canvas "PSL Factory · PM line stations" (https://claude.ai/artifact/HSxGkxPJVPMKBvpHQSWZR9). Each line has one page, with desktop boards on top and phone boards under them. The rules behind them are in `design/canvas/pm-lines/STATIONS-SPEC.md`.

## How to test one line

Test on the live app, as the real people, on a real project (Lendora or Kickvale). Start the line the way a user would, then go station by station to the verified result. Check every screen at desktop and at phone width.

### 1. Does it start where the work really starts?
- Who starts it, and can they find it under a name they recognise?
- If an earlier line hands it on (Release → Go-live → Hypercare → Handover → Closure), does it start by itself? Nobody should have to start it again by hand.
- Does it open on station 1 with the right person's turn?

### 2. Does each station look like its board?
Put the live page next to its board, desktop then phone.
- **Station bar:** the same stations, names and order. The current one is highlighted and says whose turn it is. Every station can be clicked, and past stations open read-only.
- **Page heading:** line name, then the project, client and bid line under it.
- **Left panel:** "Tola's draft · change anything" with the rows. The right panel is the sticky summary, which "updates as you change".
- **Row rules from Costing:**
  - × is last, after Why?. There are no source chips and no addendum.
  - You click into a field to edit. There are no Keep/Edit/Remove buttons.
  - The summary is sticky and only as tall as its content.
  - "Changed · was …" tags float on the field and never shift the layout.
  - Tags, toggles and steppers are only as wide as their contents.
  - There's room above the confirm button.
- **Reports and client documents:** the review station has "Download PDF" at the top of the right panel, and it opens the document as the client will see it (like Costing's SOW).
- **Phone:** the phone station bar ("2 of 5"), stacked rows, and the confirm bar at the bottom.

### 3. Does Tola suggest and the person decide?
- Is the station pre-filled by Tola from what the project already holds? The person should never start from an empty form.
- Does every suggestion have a Why? that shows where it came from, in plain words?
- If the person changes something, does it show "Changed · was …" and update the summary?
- The person's confirm is the decision. Tola's suggestion never is.

### 4. Does it ask for anything we already know, or for nothing useful?
- Typed references, project names or IDs: remove them.
- Picking people: a plain picker of the project's people, with the right one pre-selected when there is only one.
- **Proof** is optional for internal records. Never ask for an unrelated record as proof. On line 6 we found "Set an owner" asking for a "Policy decision · version 14" as proof (finding 11); watch for the same pattern in Hypercare, Handover and Closure.
- Dates use our date field.

### 5. Does the next person get it, and does it finish?
- After each confirm, does the line move to the next station? Does the next person see it in My work, under the right tab?
- Sign in as each approver the line needs (the PMO Lead, CTO or CEO) and do their station. Check that the right person can act and the wrong one can't.
- Does it reach the verified result, and does the hand-off to the next line happen?
- If there's a rework path ("Return", "Asked for changes"), take it once: it should go back to the right station and keep history.

### 6. Plain words, no dead ends
- "Why it is stuck" and every refusal says, in business words, what is wrong and what to do next. If someone else is needed, it names them.
- There's one correct "Your turn / Not your turn" label.
- Empty states link to where the missing thing is made.
- If the product can't do something a board shows, the page says "PSL to confirm". Nothing is invented.

## How to write what you find

Add each finding to `delivery/connect/LIVE-TEST-FINDINGS-10DEC.md` under the next number. Use this shape, the way the design engineer asks:

```
## <n>. <Line>: <what is wrong, in one line> (<time>, live, work <id>)
- **Why:** what is wrong and why it matters to the person using it.
- **Where:** the page, work number, station, and desktop or phone.
- **What:** the fix, in plain words.
```

Fix the findings, then test the line again from the start until it runs clean to the verified result. Then mark the line in `docs/lines/LINE-STATUS.md` as tested, with the PR numbers.

## Already known on your lines
- **11 Leadership report (finding 9).** These are held for PSL:
  - project status and top risk;
  - money in;
  - who it goes to;
  - the covering note.

  Download PDF opens the browser's print window because there's no PDF renderer for this report yet. The design engineer has an open question: should Draft stay editable after drafting?
- **Business decisions.** Who approves what, money and client terms are asked, not decided in code. Write them as "PSL to confirm" and list them in the PR.

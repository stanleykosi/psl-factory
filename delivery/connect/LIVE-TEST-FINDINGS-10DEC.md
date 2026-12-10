# Live test findings, 10 Dec 2026

Each finding says where it was seen, what happened, why it matters, and the fix. Status: open, fixing (with branch), fixed (with PR), or held (needs the design engineer or PSL).

## Minutes (L08)
1. **Who was there leaves out the client.** Where: work 17, Confirm decisions & actions. What: Tola found Ojowa Odunayo (Lendora) in the transcript and gave Ojowa two actions, but the attendee list only offers PSL staff. Why it matters: the client minutes say who attended, and a client attendee can own an action but cannot be listed as present. Fix: let the PM add client attendees, and pre-fill them from Tola's reading as the boards show ("4 people: 2 from PSL, 2 from Harbourline"). Status: open, goes into the L08 build.
2. **Old minutes can't move to the new reading setting.** Where: work 10 (MTG-001). What: after Tola's transcript reading was switched on, work 10 stops with "policy_changed: explicit revalidation required". Adopting the new setting needs one person who holds both "manage (factory)" and "activate policy" on Lendora, and nobody on live does. Why it matters: every minutes work in flight when a setting changes gets stuck with no way forward. Fix: needs a decision on who may adopt a changed setting for an in-flight work. Work 17 replaces work 10 for the demo. Status: held for the design engineer.

## Weekly report (L10)
3. **Stuck with no button.** Where: work 11, Publish to the client. What: "Why it is stuck" says "Selected native report inventory changed; explicitly review the current source snapshot", but the page has no control to do that review. The More menu offers only Pause and Cancel. Why it matters: the PM is told to act but cannot, and the wording is technical. Fix: in the L10 build, show the PM what changed since the draft and a "Review the new records" button that makes Tola redraft; then the PMO Lead reviews again. Status: open, goes into the L10 build.

## Everywhere
4. **Technical "Why it is stuck" text.** Where: works 10, 11 and 17. What: messages such as "policy_changed: explicit revalidation required; budget is not reset", "BUDGET_EXHAUSTED: aggregate work allowance…" and "Human confirmation of actual decisions, attribution and commitments required". Why it matters: the product rule is plain business language. Fix: map each stop to a plain sentence with the next action; the new station pages replace this panel. Status: open, covered by each line's build.
5. **Work pages are slow to open.** Where: /work/10, /work/11, /work/17. What: about 15–20 s on "Loading…" before the page shows. Why it matters: every station page will feel broken. Fix: find the slow API call (the network list showed repeated /work and /role-dashboard calls). Status: open.
6. **A refused database step burned the whole allowance.** Where: works 10 and 11 overnight. What: the publication refusal retried every few minutes until all 40 steps were used. Fix: PR in progress on fix/step-database-errors. The 67 steps lost on works 10 and 11 were given back with `resume_report_publications` at 02:10 (audited; nothing deleted). Status: fixing.

## 7. Live browser lost its sign-in after the restart (05:45)
- **Why:** the restart cleared the browser pane's session cookie, and sign-in needs a password. I don't enter passwords.
- **Where:** localhost:3002/sign-in.
- **What:** live browser tests of L01 and L04 (merged in #311) wait until the design engineer signs in on the pane as Camala, or names another way in. The builder checked both lines at 1440 and 390 on a copy database before merging.

# Design concepts

Each concept is a distinct direction applied to the same key screens with the same
real content, so the client compares directions, not content. One line per concept
records its decision: proposed, chosen, merged or rejected.

Key screens in every concept, in this order: Work queue (desktop, the screen people
see most), Work item (desktop, carries the core journey J-01/J-04), Decision (phone,
J-02). Content is the same sample set in all three and is labelled as sample data
(R-06): six work items across invoice, commercial, go-live, planning, payroll and
closure lines, and one invoice decision.

Named sections, identical in every concept so sections can be mixed:
- Work queue: SEC-nav, SEC-floor, SEC-queues, SEC-list
- Work item: SEC-header, SEC-facts, SEC-stations, SEC-agent, SEC-decision
- Decision (phone): SEC-ask, SEC-detail, SEC-actions

## Decisions

- CON-A | rejected | Control room - people who handle a lot of work want a dense, dark, keyboard-fast console where every state is readable at a glance | refs: REF-01, REF-02, REF-04, REF-05, REF-06
- CON-B | rejected | Studio ledger - PSL is a design studio, so its factory should read like a calm, well-set document that anyone can pick up without training | refs: REF-03, REF-07, REF-08, REF-12
- CON-C | chosen | Assembly line - the stations are the product, so every screen is organised around the line a piece of work travels and the facts it has earned | refs: REF-04, REF-06, REF-09, REF-11
- CON-D | rejected | Linear-style - work feels like a fast, quiet issue tracker: lists grouped by state, a progress glyph per item, properties at the side and a command bar | refs: REF-01, REF-02, REF-03

## CON-A Control room

- Thesis: PMO and Finance staff live in the factory all day; a dense dark console with a live schematic of the floor lets them scan many items, see state instantly and act without hunting.
- Type: Geist for everything, Geist Mono for IDs, times and amounts; 13px body, 12px table, 20/28px headings; tight leading.
- Colour: Ground #0E1113, Panel #161A1E, Line #2A3136, Text #E7EBED, Muted #9BA6AC, Signal amber #F0A43A (waiting and attention), Clear green #43C59E (verified), Flag coral #FF8466 (stops and uncertain).
- Layout and density: left navigation rail, 36px rows, 8px grid, 6px radius; about 14 work items visible on a laptop screen.
- Components: flat panels separated by 1px lines, small status chips with a dot and the state word, keyboard hints on primary actions.
- Imagery and icons: no imagery; the floor is a live line-and-node schematic; 1.5px stroke icons.
- Fits best when: speed and volume matter most; feels technical and heavy for occasional users and the CEO, and dark screens are harder in bright offices.
- Built from: REF-01 activity trail and item stepping; REF-02 compact cards with counts; REF-04 lanes and the "it recovers" story; REF-05 status-dot table; REF-06 nodes and joins for the floor.
- Canvas page: con-a

## CON-B Studio ledger

- Thesis: most users are not operators; a light, spacious, editorial layout that reads like a well-made project document builds trust and makes each fact easy to find.
- Type: Newsreader (serif) for headings and key figures, Instrument Sans for interface text; 15px body, 34/44px headings, generous leading.
- Colour: Paper #FFFFFF, Mist #F2F3F5, Ink #1A1D23, Slate #5A6270, Ultramarine #2F45C9 (actions), Moss #23704F (verified), Ochre #9A5B00 (waiting and stops).
- Layout and density: top navigation, content-led single column with a right margin for decisions, 56px rows, 14px radius; about 7 work items visible on a laptop screen.
- Components: soft cards with hairline borders, pill tabs, sentence-style status ("Waiting for Finance Lead since 10:40"), large calm buttons.
- Imagery and icons: an isometric line-drawn factory floor illustration that marks live counts at each station; rounded 1.75px icons.
- Fits best when: clarity and first impressions matter, including for leadership; shows fewer items at once, so heavy daily users scroll more.
- Built from: REF-03 isometric line drawing for the floor; REF-07 illustrated mood and the view switch; REF-08 split invoice counts and right-aligned amounts; REF-12 calm light shell and "what needs me today" home.
- Canvas page: con-b

## CON-C Assembly line

- Thesis: the factory's own model is the clearest interface; every screen leads with the line a piece of work travels and the separate facts it has earned, so nobody mistakes a draft for an approval.
- Type: Archivo (expanded weights) for headings and station names, IBM Plex Sans for text, IBM Plex Mono for IDs and amounts; 14px body, 28/40px headings.
- Colour: Steel #EEF0ED (ground), White #FFFFFF (surfaces), Graphite #1F2427 (ink and rules), Signal orange #D8461F (PSL accent and current station), Blue #2459D6 (actions), Green #22764A (verified), Amber #8A5A00 (waiting).
- Layout and density: a station track across the top of each work view, a facts strip under it, then content; 44px rows, 2px radius, 2px graphite rules; about 10 work items visible on a laptop screen.
- Components: station blocks with numbered steps, a six-fact strip (drafted, reviewed, approved, sent, receipt recorded, verified) with paid kept apart, agent steps in their own tinted column, square buttons.
- Imagery and icons: no imagery; the floor is an animated assembly track where work items move as tokens between stations; square-capped 2px icons.
- Fits best when: users need to understand where work is and why it is held; the strong structure and orange accent are bold, and the track takes vertical space on small phones.
- Built from: REF-04 station lanes and recovery story; REF-06 nodes and joins; REF-09 agent filling fields visibly beside the item; REF-11 agent step ticks and progress.
- Canvas page: con-c

## CON-D Linear-style

- Thesis: PSL's people already know modern issue trackers; borrowing Linear's interaction patterns (grouped lists, progress glyphs, properties panel, activity feed, command bar) makes the factory feel familiar and fast, with PSL's own colour and content.
- Type: Inter for everything at 13px, medium weight for titles, tabular numbers; one 22px title per screen.
- Colour: Charcoal #101114 (ground), Panel #16171B, Line #26282E, Text #E3E4E8, Muted #8C919B, PSL orange #E8693E (accent and "needs you"), Green #4CB782 (verified), Amber #D9A23C (waiting), Coral #EB6E6E (stops). Not Linear's indigo.
- Layout and density: sidebar with Inbox and lines listed like teams, grouped list with 40px rows, right properties panel on items, 6px radius.
- Components: station-progress circle (fills as stations complete), state group headers with counts, property rows, activity feed entries that name the actor type, a bottom action bar on phone.
- Imagery and icons: none; thin 1.5px icons and the progress circle as the signature.
- Fits best when: users are comfortable with modern work tools and want speed; close to concept A in feel, and it leans on another product's conventions rather than a PSL identity.
- Built from: REF-01 issue detail, activity and item stepping; REF-02 grouped cards with counts; REF-03 line-drawing restraint.
- Canvas page: con-d

Recommendation: CON-C, because it makes the factory's rules visible (R-01, R-03) for every role, with CON-B's light readability as the fallback if PSL finds C too bold. The client decides.

## Section map

Only when concepts are mixed: which concept each section comes from.

## Client feedback

- 2026-11-12 — design engineer (hunchoweb) — chose CON-C Assembly line overall; A and B not taken forward. Asked for an AI assistant, as a page or a drawer, which needs a scope change first. PSL confirms the direction when it approves the design.
- 2026-11-12 — design engineer — asked to also see a Linear-style concept; CON-D added for comparison, CON-C stays chosen until decided.
- 2026-11-12 — design engineer — stays with CON-C; D not taken forward. The assistant becomes its own page in C's style (scope v2: S-10, J-10, J-11, R-08).
- 2026-11-12 — design engineer — mascots named: Tola (PMO agent), Chidi (Finance agent), Zainab (HR agent). PSL to confirm no staff share these names.

## Station page (6 Dec 2026)

6 Dec update: the design engineer rejected A to D ("too scattered, everything mushed up in one board") and asked for 3 or 4 more, each on its own board, keeping the current block station bar. E to H each have their own canvas page with a desktop (1440) and phone (390) board and a note; all four use the same case and numbers (Developer changed from 2 x 40 to 1 x 60: 263 days, ₦22,490,000 becomes 243 days, ₦20,490,000; running costs ₦750,000; about 12 weeks). The older text below describes A to D and is kept as a record.

Open concepts for the work page, drawn on the main canvas page "Open concepts (to decide)" as `STATION-page-concepts.dc.html`. The case is Harbourline Fleet Tracker, Commercial line, station 2 of 9 (Estimates), with Scope done. Principles from the design engineer: Tola proposes and a person confirms or changes, with an inline "Why?"; proof only for things from outside PSL (internal decisions record who confirmed and when); one station at a time with reference info beside it; Pause, Resume and Cancel in a More menu. Every concept has a desktop (1440) and a phone (390) artboard with the same eight named sections: Header and station bar, Task area, Tola's proposal, Edit a row, Why? answer, Confirm, Reference info, More menu. Builds on LINE-commercial-desktop and the work item boards on page "Work item, decisions and responses". Sample data labelled as such (R-06).

- CON-SP-A | rejected (6 Dec: too scattered, all in one board) | Focus card + reference rail - one centred card for the current station, with the evidence in a tabbed right rail | tradeoff: calmest and easiest to learn, but one reference tab at a time and the card scrolls on a long estimate | best at: people who use it a few times a week
- CON-SP-B | rejected (6 Dec: too scattered, all in one board) | Conversation-first - Tola's proposal is a message with the editable table inside; Why? answers are replies; Confirm ends the thread; reference in a collapsible drawer | tradeoff: warmest and clearest history, but a long thread can bury the table and edits happen in a bubble | best at: first-time and occasional users
- CON-SP-C | rejected (6 Dec: too scattered, all in one board) | Sheet - a dense editable grid (role, people, days, total, rate, cost, Tola's numbers), Tola's reason expands under the row, sticky totals footer with Confirm, stations as tabs | tradeoff: fastest to scan and edit, but dense and technical | best at: PMs who cost several projects a week
- CON-SP-D | rejected (6 Dec: too scattered, all in one board) | Side-by-side - Tola's proposal read-only on the left, "Your version" editable on the right with changes highlighted, sticky bar with Confirm, Ask Tola, Reset to Tola's | tradeoff: changes are obvious and reversible, but needs width and switches between two views on a phone | best at: reviewers who approve changes
- CON-SP-E | rejected (6 Dec: F chosen) | Guided steps (`STATION-e-desktop` and `STATION-e-phone`, page station-e) - one role at a time: Tola proposes, the PM tunes People and Days each with big steppers, the result and the team totals update live, role tabs check off, Tola sits beside with her Why? answer | tradeoff: easiest and most satisfying for occasional users, but eight steps and slower than a table for someone who knows all seven roles | refs: REF-33, REF-38, REF-35, REF-11 | best at: PMs who cost a few projects a week
- CON-SP-F | chosen (design engineer, 6 Dec 2026) | Live receipt (`STATION-f-desktop` and `STATION-f-phone`, page station-f) - all seven roles as editable rows with small steppers beside a receipt that shows team days, cost, the saving against Tola's numbers, running costs, subtotal and a 12-block length bar, with Confirm under it | tradeoff: fastest to see what a change does and nothing hidden, but the densest of the four | refs: REF-34, REF-38, REF-09 | best at: PMs who want the whole estimate and the total at once Update 7 Dec: Overview | History tabs kept (top right); History removed from Reference. Update 7 Dec (costing on one page): Costing line on one page (line-costing) with all nine stations + setup; the four missing stations (Costing, Bid outcome, SOW, Client signs) are drawn as STATION-f-costing, STATION-f-bidoutcome, STATION-f-sow and STATION-f-clientsigns, desktop and phone. Update 7 Dec (every line): Station types A-E (STATION-types: propose and confirm, review and decide, record what happened, send and check delivery, waiting or automatic); one page per line (LINE-*-stations), each holding that line's stations as desktop and phone Live receipt frames.
  - F applied to Scope - `STATION-f-scope-desktop` and `STATION-f-scope-phone`, page station-f-scope (6 Dec 2026)
  - Scope: add line = option 4; roomier rows (design engineer, 7 Dec 2026) - chose option 4 on `STATION-f-scope-add-concepts` (header "+" icon plus a quiet "Add a line" row at the end of each group) and asked for breathing room between lines. Applied to the Scope boards and the option 4 block: rows 56px with an 8px gap and soft divider, 18px above each group heading; desktop left panel scrolls inside itself with the receipt and Confirm in view; phone board is 2104px tall.
  - F applied to Price & billing split - `STATION-f-price-desktop` and `STATION-f-price-phone`, page station-f-price
  - F applied to Approvals (Finance's view) - `STATION-f-approve-desktop` and `STATION-f-approve-phone`, page station-f-approve
  - F applied to SOW review (PMO Lead) - `STATION-f-sowreview-desktop` and `STATION-f-sowreview-phone`, page station-f-sowreview
  - F applied to Setup, Costing rule - `SETUP-costing-f-desktop` and `SETUP-costing-f-phone`, page setup-costing-f
  - Rule for all F boards: changed rows keep the light orange fill and a Changed tag with what it was; no left bar or left border accent on rows (design engineer, 6 Dec 2026).
- CON-SP-G | rejected (6 Dec: F chosen) | Plan board (`STATION-g-desktop` and `STATION-g-phone`, page station-g) - roles as lanes on a 12-week grid, bar length is days and height is people, Tola's version kept as a dashed ghost behind the PM's bar, totals and Confirm beside | tradeoff: most visual and most fun, but week positions are only a sketch (planning sets real dates) and the phone edits one role in a sheet | refs: REF-39, REF-04, REF-38 | best at: PMs who think in time and load
- CON-SP-H | rejected (6 Dec: F chosen) | Review by exception (`STATION-h-desktop` and `STATION-h-phone`, page station-h) - Tola marks the roles she is unsure about; the PM checks only those (here Developer changed, Security to check), the rest stay agreed and open in one tap; a seven-square progress row; Confirm wakes when the last flagged role is checked | tradeoff: quickest and calmest, but the PM must trust Tola's confidence and the agreed roles are not on show | refs: REF-23, REF-09, REF-35, REF-36 | best at: PMs who want to spend time only where it matters
- CON-SP-RULE | proposed | Costing rule, simplified (`SETUP-costing-rule-simple.dc.html`, Setup) - one organisation-wide screen: 11 roles with a daily rate, three margins (Standard 20, Baseline 15, Floor 10), contingency 10 percent of team cost, currency NGN, an automatic sample check, and a rule-owner (PMO Lead) plus Finance confirmation shown as "Confirmed by … · date" before "Use for PSL"; the board shows the PMO Lead confirmed and Finance pending | tradeoff: removes monthly rates, working days, typed price checks and proof uploads, so nothing to maintain beyond the rates themselves | best at: setting the rule once and seeing at a glance whether it is in use

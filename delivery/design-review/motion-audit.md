# Motion audit: design rules against the built frontend

Read from `origin/main` at 86f00654 (30 Nov 2026), `frontend/src` only. Paths below are relative to `frontend/`. Nothing was run; this is a code read.

Rules come from `design/system/project/README.md` (## Motion, ## Mascots), `tokens.json` `motion`, the component READMEs and `design/components.md`.

Tokens defined in `src/styles/tokens.css:78-80`: `--motion-fast: 120ms`, `--motion-station: 280ms`, `--ease-out: cubic-bezier(0.2, 0, 0, 1)`. **No code uses them.** `grep "var(--motion"` and `var(--ease` find nothing in `src`. Every duration in the app is a hard-coded literal.

## Summary

| Status | Count |
|---|---|
| Matches | 6 |
| Different | 8 |
| Missing | 6 |
| In code, not called for by the rules | 4 |

Top gaps, in order of visible effect:

1. No station-token slide anywhere (rule: 240-320ms ease-out). Station changes snap.
2. No GSAP in the project (`package.json` has `three` only). Mascot pose changes are an instant `src` swap, not a cross-fade.
3. Overlays (Drawer, Dialog, BottomSheet, Toast, Menu/Select popover, Tooltip) have no entrance or exit at all; `--ease-out` is never applied.
4. Reduced motion is "turn it off" everywhere; the rule asks for a 120ms cross-fade for state changes. None exists.
5. `--motion-*` and `--ease-out` tokens are unused; the one place the 120ms rule is met it is by literal `120ms ease-out`, and the curve is the CSS keyword `ease-out`, not `cubic-bezier(0.2, 0, 0, 1)`.

## Rule by rule

### 1. Station token slide: 240-320ms, ease-out `cubic-bezier(0.2,0,0,1)`, GSAP in the build

**Missing.** `StationTrack` (`src/components/StationTrack.tsx:15-35`) and `MiniStationBar` (`src/components/MiniStationBar.tsx`) render the current station statically; the only movement is `scrollIntoView({ block: 'nearest', inline: 'nearest' })` at `StationTrack.tsx:21`, which is an instant jump (no `behavior: 'smooth'`). No CSS `transition` exists on `.psl-track` / `.psl-station` (`src/styles/psl-bundle.css:317-320`). No GSAP import in `src` (`grep gsap` empty; `package.json` lists `three` 0.187.0 only). A change to the next station is a re-render, with no slide and no fill-in of "the fact it earned".

### 2. Hover, chevron, disclosure triangle: 120ms

- **Matches (partly).** Button hover: `src/styles/psl-bundle.css:32` `transition: background-color 120ms ease-out, box-shadow 120ms ease-out` on `.psl-btn`. Select chevron: `:128` `transform 120ms ease-out`. Disclosure triangle: `:425` `transform 120ms ease-out`. Duration is right.
- **Different.** The easing is the keyword `ease-out`, not the token curve `cubic-bezier(0.2, 0, 0, 1)`, and the literal `120ms` is used instead of `var(--motion-fast)` (all three lines above).
- **Different.** Hover rules for the other controls (`.psl-btn--start:hover` `:37`, `--confirm` `:40`, `--dark` `:43`, `--secondary` `:46`) inherit the base transition only if they are `.psl-btn`; links (`.psl-link` underline 1px to 2px on hover, Link README) and icon buttons (`.psl-iconbtn--bare:hover`, `:245`) have no transition and change instantly.
- **Matches the rule's intent.** Focus ring is deliberately instant: `:16` `transition: none !important` on `:focus-visible`.

### 3. Overlays entering: ease-out

**Missing.** `Drawer` (`.psl-drawer` `:405`), `Dialog` (`.psl-dialog` `:416`), `BottomSheet` (`.psl-sheet` `:411`), the scrim (`.psl-scrim` `:404`), `.psl-pop` menus and select lists (`:133`), `Tooltip` (`.psl-tip` `:429`) and `Toast` (`.psl-toast` `:240`) have no `transition`, `animation` or `@starting-style`. They appear and disappear in one frame. The Drawer README says "opens from the right"; Sheet README says "rises from the bottom" and "Swipe down or close dismisses". Only the swipe-down gesture exists (`src/components/BottomSheet.tsx:15,35,49`, pointer-only) and it has no visual follow or settle animation either. No exit animation exists for any overlay.

### 4. Reduced motion: no movement, 120ms cross-fade for state changes

- **Different.** The code's reduced-motion handling is removal only:
  - `src/styles/psl-bundle.css:495-499` stops `.psl-now`, `.psl-busy i`, `.psl-avatar-wrap.is-working::after` animations, sets `.psl-busy i` opacity to 1, and sets `transition: none` on `.psl-btn`, `.psl-select .psl-chev`, `.psl-disclosure summary::before`.
  - `src/features/workspace/workspace.css:210-212` `.ws * { transition: none; animation: none; }`.
  - Nothing replaces the removed motion with a 120ms cross-fade. Under reduced motion the hover colour change on buttons also loses its transition, so it becomes instant; the rule asked for a 120ms fade there.
- **Missing.** No `prefers-reduced-motion` handling for any entrance (there are none to remove) and no cross-fade for station changes or pose swaps (those do not animate in either mode).
- **Matches.** The 3D floor honours it (see rule 7). Overview forces the flat floor under reduced motion and says so (`src/features/overview/OverviewPage.tsx:20,176,182,234`).
- Per-feature coverage: `prefers-reduced-motion` appears only in `psl-bundle.css`, `workspace.css`, `floor/scene.ts:80` and `OverviewPage.tsx:20`. Any new animation added elsewhere would have no guard; the `.ws *` blanket covers the Workspace feature only.

### 5. Mascot pose cross-fade (GSAP), instant swap under reduced motion

**Different (and GSAP missing).** The pose is a plain `<img src={`/agents/${agent}-${pose}.png`}>` in `src/features/assistant/SidePanel.tsx:37-38`, so every pose change swaps instantly whether or not motion is reduced. There is no cross-fade and no GSAP. The assets exist (`public/agents/{tola,chidi,zainab}-{idle,working,done,cant,waiting}.png`). Reduced-motion behaviour (instant swap) matches only by accident, because the normal path is also instant.

Avatar "working" ring: README says "a thin blue ring turns around the agent's avatar while it works (stops when motion is reduced)". **Matches.** `psl-bundle.css:364-365` `psl-spin 1.1s linear infinite`, stopped at `:496`.

### 6. Dense screens do not animate content while people read

**Matches.** No transition or animation on `.psl-table`, work list rows (`WorkRows`), queue, decisions or Finance tables. Row hover and focus change instantly. The only content-adjacent motion is the pulse on the current step marker (see "not called for", `.psl-now`) and the 900ms busy dots on buttons, neither of which moves layout.

### 7. Factory floor: 3D tokens along each line; reduced motion shows counts without movement

- **Matches (reduced).** `src/features/floor/scene.ts:80` reads the media query; `:581-600` `animate()` with `still`: belts stay put, boxes hidden (`m.mesh.visible = !still`), lamps not pulsed, hover lift snaps (`f = 1`). `:603-620` the frame loop stops by itself under reduced motion or while the tab is hidden (`document.hidden`). `OverviewPage.tsx:182` `can3d = webgl && !reduced && !phone && !failed`, so reduced motion users get the flat floor with counts and the hint at `:234`.
- **Different (normal motion).** Boxes loop continuously along each belt (`scene.ts:588-591` `frac(m.k + t * 0.12)`, belt slats `t * 0.045`), a decorative conveyor. The rule says tokens move "along each line as tokens between square stations" to explain state; here they move constantly regardless of state change. The lamp pulses (`:593-594`, `1 + 0.18 * sin(t * 3)`).
- **Different.** The hover lift eases with `1 - exp(-dt * 10)` (`:595-600`), time constant 100ms, settling in roughly 300ms, but it is not the token curve.

### 8. Component README entrances

| Component | README says | Code | Status |
|---|---|---|---|
| Drawer | opens from the right over the page, scrim | no slide, no scrim fade (`psl-bundle.css:404-405`) | Missing |
| BottomSheet | rises from the bottom; swipe down dismisses | swipe handler exists (`BottomSheet.tsx:35-49`), no rise, no follow | Different (gesture only) |
| Dialog | confirm over scrim | no entrance (`:416`) | Missing |
| Toast | stays 6s, live region drawn first, words written a moment later; hover/focus holds it | `TOAST_MS = 6000` (`Toast.tsx:17,43`), words written after a `setTimeout(..., 0)` (`:34`); no entrance or exit motion | Matches (timing), no entrance (Missing) |
| Tooltip | after 300ms on hover and keyboard focus | `TOOLTIP_DELAY_MS = 300` (`Tooltip.tsx:9,20`) | Matches |
| SearchField | after 2 characters, 200ms pause | `SEARCH_PAUSE_MS = 200` (`SearchField.tsx:12,36`) | Matches |
| Loading / AgentChecklist | squares pulse; reduced motion: stops, words carry the state | `.psl-busy` (`:66-68`, `steps(1)` blink) and `.psl-now` (`:390-391`) stop at `:496-497` | Matches |
| Select | chevron turns when open | `:128` 120ms | Matches (duration; see rule 2) |
| Disclosure | triangle turns when open | `:425` 120ms | Matches (duration) |

The pass/fail line above counts Toast timing, Tooltip, SearchField, Loading, Avatar ring and the 3D reduced-motion handling as the six Matches; the 120ms hover rows are counted as Different because of the easing and the unused token.

## In code, not called for by the rules

1. **`.psl-now` pulse** (`psl-bundle.css:390-391`): 1.4s ease-in-out infinite opacity pulse on the current step box (`AgentChecklist.tsx:70`, `WorkItemOverview.tsx:96`) and on the tag pulse dot (`Tag.tsx:24`). The README mentions pulsing only to say it stops under reduced motion, so this is allowed by the components but is not in the Motion rules.
2. **`.psl-busy` button/uploading dots** (`:66-68`, 900ms `steps(1)` infinite) on `Button` busy state and the Composer (`Button.tsx:40`, `Composer.tsx:80,156`). Not in the Motion rules; Loading README covers it.
3. **3D belt conveyor and lamp pulse** (`scene.ts:588-594`), continuous looping motion not tied to a state change (see rule 7).
4. **3D hover lift easing** (`scene.ts:595-600`), D-159, not in the rules.

`scrollIntoView` in `StationTrack.tsx:21` and `scroll-behavior` are not animated (no smooth scrolling anywhere: `grep scroll-behavior|smooth` is empty).

## Suggested order for a fix pass (not done here)

1. Use `var(--motion-fast)` and `var(--ease-out)` in the five existing transitions; drop the literals.
2. Add GSAP (or CSS) for the station token slide on `StationTrack` and `MiniStationBar`, with a 120ms opacity cross-fade under reduced motion.
3. Add enter transitions for Drawer, BottomSheet, Dialog, Toast, scrim, `.psl-pop` (ease-out, `--motion-fast` for fades and `--motion-station` for slides) with a reduced-motion cross-fade.
4. Cross-fade the mascot pose in `SidePanel.tsx` (GSAP per the README) with an instant swap under reduced motion.
5. Decide whether the continuous 3D conveyor stays; if the rule is state-driven movement, tokens should move only when a station changes.

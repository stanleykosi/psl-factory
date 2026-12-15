# DateRangeField

One select-style box for a period: **1 Nov – 30 Nov 2026**, or "Choose dates" when empty. Nothing is typed and there is never a browser date input. Use it where a page asks for a from-and-to (a report period, an Overview custom range); use DateField for one day.

- Same border, focus and ▾ arrow as every dropdown. A range inside one year writes the year once ("1 Nov – 30 Nov 2026"); across two years it writes both ("20 Dec 2026 – 3 Jan 2027"); one day reads as a single date.
- It opens a panel under the box that stays in view: **two months side by side** (one month on a phone), with previous and next month arrows at the outer edges.
- Click a first day, then a last day. The days between fill a light tint (`action-tint`) and the two ends are filled `ink`. Moving over a day previews the range. A click before the start starts again.
- **Quick choices** sit on the left on desktop and above the months on a phone: Last 7 days, Last 30 days, This month, Last month, This quarter, This year. A choice fills the range; Apply keeps it. A choice that ends on a day that is not allowed is shut off (struck through).
- Footer: **Clear** (a text button) empties the range and closes; the middle says what is chosen ("10 Nov – choose the last day"); **Apply** (primary) stays off until both days are chosen. Esc or a click outside closes without applying.
- Days that are not allowed (before `min`, after `max`, or `unavailable(iso)` returns a reason) are struck through and say why to a screen reader.
- Keys: arrows move a day or a week, Home/End the start or end of the week, Page Up/Down a month, Enter or Space chooses, Esc closes and returns focus to the box.
- The value is `{ from, to }` as ISO dates (`2026-11-01`), both `''` when empty.
- States: placeholder, open (blue border, ▴), filled, error, disabled.

`DateRangePanel` is the same panel without the box, for a trigger that is not a select (the Overview's Custom tab).

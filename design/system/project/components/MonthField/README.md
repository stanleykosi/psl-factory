# MonthField

One select-style box for a month: **November 2026**, or "Choose month" when empty. Nothing is typed and there is never a browser month input. Use it where a page asks for a reporting month or a forecast start.

- Same border, focus and ▾ arrow as every dropdown.
- It opens a panel under the box that stays in view: the year with previous and next year arrows, and a 4 × 3 grid of months (Jan to Dec).
- The current month is outlined, the chosen month filled `ink`, and months that are not allowed are struck through. The reason (for example "Not happened yet") is the cell's hover text and is read by a screen reader.
- Choosing a month closes the panel. Esc or a click outside closes it without changing the month.
- Keys: arrows move a month or a row, Home/End the start or end of the row, Page Up/Down a year, Enter or Space chooses, Esc closes and returns focus to the box.
- The value is `"2026-11"`, or `''` when empty.
- States: placeholder, open (blue border, ▴), filled, error, disabled.

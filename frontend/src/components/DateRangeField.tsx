"use client";

// DateRangeField (design/system/project/components/DateRangeField): one select-style box that reads "1 Nov – 30 Nov 2026".
// It opens a panel with two months side by side (one on a phone) and quick choices (Last 7 days ... This year). Click the
// first day, then the last: the days between take a light tint and the two ends are filled ink; moving over a day
// previews the range, and a click before the start starts again. Apply keeps the range, Clear empties it, Esc or a
// click outside closes without applying. Keys: arrows move a day or a week, Home/End the start or end of the week,
// Page Up/Down a month, Enter or Space chooses. Nothing is typed. The value is { from, to } as ISO dates, both '' when empty.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "./Button";
import { FieldLabel, FieldMessage, useFieldIds, type FieldText } from "./Field";
import { IconButton } from "./IconButton";
import { cx, usePhone, useKeepInView, useOutsidePress } from "./internal";
import {
  daysIn,
  fromIso,
  isoText,
  MONTH_NAMES,
  MONTHS,
  shift,
  shiftMonth,
  toIso,
  todayYmd,
  WEEKDAYS,
  type Ymd,
} from "./DateField";

export type DateRange = { from: string; to: string };

export type DateRangeFieldProps = FieldText & {
  value: DateRange;
  onChange: (range: DateRange) => void;
  /** Why a day cannot be chosen, or undefined when it can. */
  unavailable?: (iso: string) => string | undefined;
  /** The first and last allowed day, ISO. */
  min?: string;
  max?: string;
  /** ISO date marked as today; the device's date by default. */
  today?: string;
  /** For past data: why a day after today cannot be chosen. The panel then opens on the previous and current month. */
  past?: string;
  hideLabel?: boolean;
  disabled?: boolean;
  id?: string;
  fieldClassName?: string;
};

/** "1 Nov – 30 Nov 2026", "20 Dec 2026 – 3 Jan 2027", "1 Nov 2026" for one day; '' for no range. */
export function rangeLabel({ from, to }: DateRange): string {
  const a = fromIso(from);
  const b = fromIso(to);
  if (!a || !b) return "";
  if (from === to) return isoText(from);
  return a.y === b.y
    ? `${a.d} ${MONTHS[a.m]} – ${b.d} ${MONTHS[b.m]} ${b.y}`
    : `${isoText(from)} – ${isoText(to)}`;
}

const dayOf = (y: number, m: number, d: number): Ymd => ({ y, m, d });

/** The quick choices, from today; the end is held to `max` where one is set. */
function quickChoices(
  today: string,
  max?: string,
): { label: string; range: DateRange }[] {
  const t = fromIso(today) ?? todayYmd();
  const lastOf = (y: number, m: number) => dayOf(y, m, daysIn(y, m));
  const prev = shiftMonth(dayOf(t.y, t.m, 1), -1);
  const q = Math.floor(t.m / 3) * 3;
  const cap = (iso: string) => (max && iso > max ? max : iso);
  const make = (label: string, from: Ymd, to: Ymd) => ({
    label,
    range: { from: toIso(from), to: cap(toIso(to)) },
  });
  return [
    make("Last 7 days", shift(t, -6), t),
    make("Last 30 days", shift(t, -29), t),
    make("This month", dayOf(t.y, t.m, 1), lastOf(t.y, t.m)),
    make("Last month", dayOf(prev.y, prev.m, 1), lastOf(prev.y, prev.m)),
    make("This quarter", dayOf(t.y, q, 1), lastOf(t.y, q + 2)),
    make("This year", dayOf(t.y, 0, 1), dayOf(t.y, 11, 31)),
  ];
}

export function DateRangeField({
  label,
  optional,
  hint,
  error,
  value,
  onChange,
  unavailable,
  min,
  max,
  today,
  past,
  hideLabel = false,
  disabled = false,
  id,
  fieldClassName,
}: DateRangeFieldProps) {
  const [open, setOpen] = useState(false);
  const ids = useFieldIds(id, { hint, error });
  const valueId = `${ids.control}-value`;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const anchorRef = useRef<HTMLDivElement>(null);
  const text = rangeLabel(value);

  useOutsidePress([anchorRef], open, () => setOpen(false));

  function close() {
    setOpen(false);
    buttonRef.current?.focus();
  }

  return (
    <div className={cx("psl-field", fieldClassName)}>
      <FieldLabel
        htmlFor={ids.control}
        id={ids.label}
        label={label}
        optional={optional}
        hidden={hideLabel}
      />
      <div ref={anchorRef} className="cmp-anchor">
        <Button
          ref={buttonRef}
          kind="bare"
          id={ids.control}
          className={cx(
            "psl-input psl-select cmp-dtfield",
            open && "is-open",
            !text && "is-placeholder",
            error && "is-error",
            disabled && "is-disabled",
          )}
          aria-labelledby={`${ids.label} ${valueId}`}
          aria-describedby={ids.describedBy}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-invalid={error ? true : undefined}
          disabled={disabled}
          onClick={() => (open ? close() : setOpen(true))}
        >
          <span id={valueId} className="cmp-dtfield__value">
            {text || "Choose dates"}
          </span>
          <span className="psl-chev cmp-selectarrow" aria-hidden="true" />
        </Button>
        {open && (
          <DateRangePanel
            value={value}
            today={today}
            past={past}
            unavailable={unavailable}
            min={min}
            max={max}
            onApply={(range) => {
              onChange(range);
              close();
            }}
            onClear={() => {
              onChange({ from: "", to: "" });
              close();
            }}
            onClose={close}
          />
        )}
      </div>
      <FieldMessage id={ids.message} hint={hint} error={error} />
    </div>
  );
}

type PanelProps = {
  value: DateRange;
  today?: string;
  /** For past data: why a day after today cannot be chosen; the panel opens on the previous and current month. */
  past?: string;
  unavailable?: (iso: string) => string | undefined;
  min?: string;
  max?: string;
  onApply: (range: DateRange) => void;
  onClear: () => void;
  onClose: () => void;
  /** Opens from the right edge of its anchor (a tab at the right of a page). */
  end?: boolean;
};

/** The panel on its own, for a trigger that is not the select box (the Overview's Custom tab). */
export function DateRangePanel({
  value,
  today: todayProp,
  past,
  unavailable,
  min,
  max,
  onApply,
  onClear,
  onClose,
  end = false,
}: PanelProps) {
  const todayIso = todayProp ?? toIso(todayYmd());
  const phone = usePhone();
  const count = phone ? 1 : 2;
  const popRef = useRef<HTMLDivElement>(null);
  useKeepInView(popRef, true);
  const [draft, setDraft] = useState<DateRange>(() => ({
    from: value.from,
    to: value.to,
  }));
  const [hover, setHover] = useState("");
  const [focus, setFocus] = useState<Ymd>(
    () => fromIso(value.from) ?? fromIso(todayIso) ?? todayYmd(),
  );
  const [view, setView] = useState<Ymd>(() => {
    const at = fromIso(value.from) ?? fromIso(todayIso) ?? todayYmd();
    const shown = { y: at.y, m: at.m, d: 1 };
    if (!past) return shown;
    // Past data: the last month shown is this month, so the panel opens on the previous and current month.
    const now = fromIso(todayIso) ?? todayYmd();
    const latest = shiftMonth({ y: now.y, m: now.m, d: 1 }, -(count - 1));
    return shown.y * 12 + shown.m <= latest.y * 12 + latest.m ? shown : latest;
  });
  // Whether a move of the focused day also moves the keyboard focus (not when an arrow button was pressed).
  const moveFocus = useRef(true);
  const focusIso = toIso(focus);
  const last = past && (!max || todayIso < max) ? todayIso : max;
  const quick = quickChoices(todayIso, last);

  const reasonOf = (iso: string) =>
    min && iso < min
      ? `before ${isoText(min)}`
      : past && iso > todayIso
        ? past
        : max && iso > max
          ? `after ${isoText(max)}`
          : unavailable?.(iso);

  useEffect(() => {
    if (moveFocus.current)
      popRef.current
        ?.querySelector<HTMLElement>(`[data-iso="${focusIso}"]`)
        ?.focus();
  }, [focusIso, view]);

  function goTo(day: Ymd, byKeyboard = true) {
    moveFocus.current = byKeyboard;
    setFocus(day);
    // Keep the day in view: the shown months start at `view` and run for `count`.
    const offset = (day.y - view.y) * 12 + (day.m - view.m);
    if (offset < 0) setView({ y: day.y, m: day.m, d: 1 });
    else if (offset >= count)
      setView(shiftMonth({ y: day.y, m: day.m, d: 1 }, -(count - 1)));
  }

  function page(by: number) {
    moveFocus.current = false;
    setView(shiftMonth(view, by));
    setFocus(shiftMonth(focus, by));
  }

  function pick(iso: string) {
    if (reasonOf(iso)) return;
    setFocus(fromIso(iso) ?? focus);
    setHover("");
    if (!draft.from || draft.to || iso < draft.from)
      setDraft({ from: iso, to: "" });
    else setDraft({ from: draft.from, to: iso });
  }

  function choose(range: DateRange) {
    if (reasonOf(range.from) || reasonOf(range.to)) return;
    setDraft(range);
    const at = fromIso(range.from);
    if (at) {
      moveFocus.current = false;
      setView({ y: at.y, m: at.m, d: 1 });
      setFocus(at);
    }
  }

  function keys(event: KeyboardEvent<HTMLElement>) {
    const weekday =
      (new Date(Date.UTC(focus.y, focus.m, focus.d)).getUTCDay() + 6) % 7;
    const moves: Record<string, () => Ymd> = {
      ArrowLeft: () => shift(focus, -1),
      ArrowRight: () => shift(focus, 1),
      ArrowUp: () => shift(focus, -7),
      ArrowDown: () => shift(focus, 7),
      Home: () => shift(focus, -weekday),
      End: () => shift(focus, 6 - weekday),
      PageUp: () => shiftMonth(focus, -1),
      PageDown: () => shiftMonth(focus, 1),
    };
    if (moves[event.key]) {
      event.preventDefault();
      goTo(moves[event.key]());
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      pick(focusIso);
    }
  }

  // A range is only drawn once it has both ends; with only the start, the day under the pointer or the keyboard previews it.
  const previewEnd = draft.to || (draft.from ? hover || focusIso : "");
  const complete = Boolean(draft.from && draft.to);

  function month(offset: number) {
    const first = shiftMonth(view, offset);
    const lead = (new Date(Date.UTC(first.y, first.m, 1)).getUTCDay() + 6) % 7;
    const total = Math.ceil((lead + daysIn(first.y, first.m)) / 7) * 7;
    const cells = Array.from({ length: total }, (_, i) => i - lead + 1);
    const weeks = Array.from({ length: total / 7 }, (_, w) =>
      cells.slice(w * 7, w * 7 + 7),
    );
    const title = `${MONTH_NAMES[first.m]} ${first.y}`;
    const spacer = <span className="cmp-rangespace" aria-hidden="true" />;
    return (
      <div className="psl-cal cmp-rangemonth" key={title}>
        <div className="psl-cal__head">
          {offset === 0 ? (
            <IconButton
              bare
              icon="back"
              label="Previous month"
              onClick={() => page(-1)}
            />
          ) : (
            spacer
          )}
          <span aria-live="polite">{title}</span>
          {offset === count - 1 ? (
            <IconButton
              bare
              icon="chev-r"
              label="Next month"
              onClick={() => page(1)}
            />
          ) : (
            spacer
          )}
        </div>
        <div
          className="psl-cal__grid cmp-rangegrid"
          role="grid"
          aria-label={title}
          tabIndex={-1}
          onMouseLeave={() => setHover("")}
        >
          <div role="row" className="cmp-cal__row">
            {WEEKDAYS.map(([short, long]) => (
              <b key={long} role="columnheader" aria-label={long}>
                {short}
              </b>
            ))}
          </div>
          {weeks.map((week) => (
            <div role="row" className="cmp-cal__row" key={week[0]}>
              {week.map((d) => {
                if (d < 1 || d > daysIn(first.y, first.m))
                  return <span key={d} role="gridcell" aria-hidden="true" />;
                const iso = toIso({ y: first.y, m: first.m, d });
                const reason = reasonOf(iso);
                const inside = Boolean(
                  draft.from &&
                  previewEnd >= draft.from &&
                  iso > draft.from &&
                  iso <= previewEnd,
                );
                const ends = iso === draft.from || iso === draft.to;
                return (
                  <span
                    key={iso}
                    role="gridcell"
                    data-iso={iso}
                    tabIndex={iso === focusIso ? 0 : -1}
                    className={cx(
                      "psl-day",
                      iso === todayIso && "is-today",
                      inside && !ends && "is-inrange",
                      iso === draft.from &&
                        previewEnd > draft.from &&
                        "is-rangestart",
                      iso === previewEnd &&
                        previewEnd > (draft.from || "") &&
                        "is-rangeend",
                    )}
                    aria-selected={ends}
                    aria-disabled={reason ? true : undefined}
                    aria-label={`${d} ${MONTH_NAMES[first.m]} ${first.y}${iso === todayIso ? ", today" : ""}${reason ? `, ${reason}` : ""}`}
                    onClick={() => pick(iso)}
                    onKeyDown={keys}
                    onMouseEnter={() => setHover(iso)}
                  >
                    {d}
                  </span>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    );
  }

  const status = complete
    ? rangeLabel(draft as DateRange)
    : draft.from
      ? `${isoText(draft.from)} – choose the last day`
      : "Choose the first day";

  return (
    // The panel only catches Esc; the buttons and days inside it are the interactive parts.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      ref={popRef}
      className={cx("psl-pop cmp-pop cmp-rangepop", end && "cmp-pop--end")}
      role="dialog"
      aria-label="Choose dates"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}
    >
      <div className="cmp-rangepop__body">
        <div className="cmp-rangequick" role="group" aria-label="Quick choices">
          {quick.map(({ label, range }) => {
            const reason = reasonOf(range.from) ?? reasonOf(range.to);
            const on = draft.from === range.from && draft.to === range.to;
            return (
              <button
                key={label}
                type="button"
                className="cmp-rangequick__item"
                aria-pressed={on}
                aria-disabled={reason ? true : undefined}
                title={reason}
                onClick={() => choose(range)}
              >
                {label}
              </button>
            );
          })}
        </div>
        <div className="cmp-rangemonths">
          {Array.from({ length: count }, (_, i) => month(i))}
        </div>
      </div>
      <div className="cmp-dtpop__foot">
        <Button kind="text" size="sm" onClick={onClear}>
          Clear
        </Button>
        <span className="cmp-rangepop__status" aria-live="polite">
          {status}
        </span>
        <Button
          size="sm"
          disabled={!complete}
          onClick={() => onApply({ from: draft.from, to: draft.to })}
        >
          Apply
        </Button>
      </div>
    </div>
  );
}

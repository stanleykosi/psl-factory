"use client";

// MonthField (design/system/project/components/MonthField): one select-style box that reads "November 2026". It opens a
// panel with the year, previous and next year arrows and a 4 x 3 grid of months. The current month is outlined, the chosen
// one filled ink, and months that are not allowed are struck through with their reason. Keys: arrows move a month or a
// row, Home/End the start or end of the row, Page Up/Down a year, Enter or Space chooses, Esc closes. Nothing is typed.
// The value is "2026-11", or '' when empty.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "./Button";
import { FieldLabel, FieldMessage, useFieldIds, type FieldText } from "./Field";
import { IconButton } from "./IconButton";
import { cx, useKeepInView, useOutsidePress } from "./internal";
import { MONTH_NAMES, MONTHS, pad, todayYmd } from "./DateField";

export type MonthFieldProps = FieldText & {
  /** "2026-11", or '' when empty. */
  value: string;
  onChange: (month: string) => void;
  /** Why a month cannot be chosen, or undefined when it can ("A report cannot be made for a month that has not happened"). */
  unavailable?: (month: string) => string | undefined;
  /** "2026-11" marked as the current month; the device's month by default. */
  today?: string;
  hideLabel?: boolean;
  disabled?: boolean;
  id?: string;
  fieldClassName?: string;
};

type YM = { y: number; m: number };

const toMonth = ({ y, m }: YM) => `${y}-${pad(m + 1)}`;

function fromMonth(text: string): YM | null {
  const match = /^(\d{4})-(\d{2})/.exec(text);
  return match && Number(match[2]) >= 1 && Number(match[2]) <= 12
    ? { y: Number(match[1]), m: Number(match[2]) - 1 }
    : null;
}

const plus = ({ y, m }: YM, months: number): YM => {
  const at = y * 12 + m + months;
  return { y: Math.floor(at / 12), m: ((at % 12) + 12) % 12 };
};

export function MonthField({
  label,
  optional,
  hint,
  error,
  value,
  onChange,
  unavailable,
  today,
  hideLabel = false,
  disabled = false,
  id,
  fieldClassName,
}: MonthFieldProps) {
  const [open, setOpen] = useState(false);
  const ids = useFieldIds(id, { hint, error });
  const valueId = `${ids.control}-value`;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const anchorRef = useRef<HTMLDivElement>(null);
  const chosen = fromMonth(value);
  const text = chosen ? `${MONTH_NAMES[chosen.m]} ${chosen.y}` : "";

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
            {text || "Choose month"}
          </span>
          <span className="psl-chev cmp-selectarrow" aria-hidden="true" />
        </Button>
        {open && (
          <MonthPanel
            value={value}
            thisMonth={today ?? toMonth(todayYmd())}
            unavailable={unavailable}
            onPick={(month) => {
              if (month !== value) onChange(month);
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

function MonthPanel({
  value,
  thisMonth,
  unavailable,
  onPick,
  onClose,
}: {
  value: string;
  thisMonth: string;
  unavailable?: (month: string) => string | undefined;
  onPick: (month: string) => void;
  onClose: () => void;
}) {
  const [focus, setFocus] = useState<YM>(
    () =>
      fromMonth(value) ??
      fromMonth(thisMonth) ?? { y: new Date().getFullYear(), m: 0 },
  );
  const popRef = useRef<HTMLDivElement>(null);
  const moveFocus = useRef(true);
  useKeepInView(popRef, true);
  const focusMonth = toMonth(focus);

  useEffect(() => {
    if (moveFocus.current)
      popRef.current
        ?.querySelector<HTMLElement>(`[data-month="${focusMonth}"]`)
        ?.focus();
  }, [focusMonth]);

  function choose(month: string) {
    if (!unavailable?.(month)) onPick(month);
  }

  function keys(event: KeyboardEvent<HTMLElement>) {
    const moves: Record<string, YM> = {
      ArrowLeft: plus(focus, -1),
      ArrowRight: plus(focus, 1),
      ArrowUp: plus(focus, -4),
      ArrowDown: plus(focus, 4),
      Home: plus(focus, -(focus.m % 4)),
      End: plus(focus, 3 - (focus.m % 4)),
      PageUp: plus(focus, -12),
      PageDown: plus(focus, 12),
    };
    if (moves[event.key]) {
      event.preventDefault();
      moveFocus.current = true;
      setFocus(moves[event.key]);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      choose(focusMonth);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
    }
  }

  function year(by: number) {
    moveFocus.current = false;
    setFocus({ y: focus.y + by, m: focus.m });
  }

  return (
    <div
      ref={popRef}
      className="psl-pop psl-cal cmp-pop cmp-monthpop"
      role="dialog"
      aria-label="Choose a month"
    >
      <div className="psl-cal__head">
        <IconButton
          bare
          icon="back"
          label="Previous year"
          onClick={() => year(-1)}
        />
        <span aria-live="polite">{focus.y}</span>
        <IconButton
          bare
          icon="chev-r"
          label="Next year"
          onClick={() => year(1)}
        />
      </div>
      <div
        className="cmp-monthgrid"
        role="grid"
        aria-label={`Months of ${focus.y}`}
        tabIndex={-1}
      >
        {[0, 1, 2].map((row) => (
          <div role="row" className="cmp-cal__row" key={row}>
            {MONTHS.slice(row * 4, row * 4 + 4).map((short, col) => {
              const m = row * 4 + col;
              const month = toMonth({ y: focus.y, m });
              const reason = unavailable?.(month);
              return (
                <span
                  key={month}
                  role="gridcell"
                  data-month={month}
                  tabIndex={month === focusMonth ? 0 : -1}
                  className={cx(
                    "psl-day cmp-monthcell",
                    month === thisMonth && "is-today",
                  )}
                  aria-selected={month === value}
                  aria-disabled={reason ? true : undefined}
                  aria-label={`${MONTH_NAMES[m]} ${focus.y}${month === thisMonth ? ", this month" : ""}${reason ? `, ${reason}` : ""}`}
                  title={reason}
                  onClick={() => choose(month)}
                  onKeyDown={keys}
                >
                  {short}
                </span>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

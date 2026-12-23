'use client';

// MoneyField (design/system/project/components/MoneyField): amounts in mono with the currency in front and two decimals by default.
// Thousands separators appear as the person types; the value kept is the exact digits typed (a string, never a
// float, never rounded). An amount not known yet is Unknown (the amber tag): null, never 0 and never blank.
// "Mark as unknown" sits under the field only where Unknown is allowed. Contract amounts are read-only and say
// where they came from. Show amounts with Money (Values.tsx).
import { createContext, useContext, useLayoutEffect, useRef, useState, type ChangeEvent } from 'react';

import { Button } from './Button';
import { FieldLabel, FieldMessage, useFieldIds, type FieldText } from './Field';
import { groupDigits as group } from './format';
import { cx } from './internal';

/** Receipts submit via buttons outside a form. Register invalid editors independently of their nullable values. */
export const MoneyValidity = createContext<((id: string, invalid: boolean) => void) | null>(null);

export type MoneyFieldProps = FieldText & {
  /** The exact usable amount ("4250000.00"), '' when empty or invalid, null when Unknown. */
  value: string | null;
  onChange: (value: string | null) => void;
  /** Shows "Mark as unknown" under the field. */
  allowUnknown?: boolean;
  currency?: string;
  /** Signed amounts are only supported where the form explicitly opts in. */
  allowNegative?: boolean;
  maxDecimals?: number;
  /** A contract amount: shown, not editable; the hint says where it came from. */
  readOnly?: boolean;
  disabled?: boolean;
  /** The label is read but not drawn, where the layout already names the field. */
  hideLabel?: boolean;
  /** An example shown while the box is empty ("PSL to confirm"). */
  placeholder?: string;
  id?: string;
  fieldClassName?: string;
};

function amountError(text: string, allowNegative: boolean, maxDecimals: number): string | undefined {
  if (!text) return;
  if (!allowNegative && /^[-−]/.test(text)) return 'Negative amounts are not allowed.';
  const amount = allowNegative && text.startsWith('-') ? text.slice(1) : text;
  if (!/^(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)$/.test(amount)) {
    return 'Use digits, commas for thousands and one decimal point, as in 1,234.56.';
  }
  if ((amount.split('.')[1]?.length ?? 0) > maxDecimals) {
    return `Enter no more than ${maxDecimals === 2 ? 'two' : maxDecimals} decimal places.`;
  }
}

export function MoneyField({ label, optional, hint, error: externalError, value, onChange, currency = 'NGN', allowUnknown = false, allowNegative = false, maxDecimals = 2, readOnly = false, disabled = false, hideLabel = false, placeholder, id, fieldClassName }: MoneyFieldProps) {
  const [invalid, setInvalid] = useState<string>();
  if (invalid !== undefined && value !== '') setInvalid(undefined);
  const problem = invalid === undefined ? undefined : amountError(invalid, allowNegative, maxDecimals);
  const error = problem ?? externalError;
  const ids = useFieldIds(id, { hint, error });
  const report = useContext(MoneyValidity);
  const invalidEditor = !!problem && !disabled && !readOnly;
  useLayoutEffect(() => {
    if (!report || !invalidEditor) return;
    report(ids.control, true);
    return () => report(ids.control, false);
  }, [ids.control, invalidEditor, report]);
  const input = useRef<HTMLInputElement>(null);
  const caret = useRef<number | null>(null);

  useLayoutEffect(() => {
    input.current?.setCustomValidity(problem ?? '');
    if (caret.current === null || !input.current) return;
    input.current.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  });

  function change(event: ChangeEvent<HTMLInputElement>) {
    const typed = event.target.value;
    const at = event.target.selectionStart ?? typed.length;
    // A keystroke can shift an existing thousands separator. Validate pasted separators as written.
    const { inputType, data } = event.nativeEvent as InputEvent;
    const previous = value === null ? '' : group(value);
    const singleEdit = (inputType === undefined || inputType === '') && Math.abs(typed.length - previous.length) === 1 && /^[\d,.]*$/.test(typed);
    const regroup = invalid === undefined && value !== null && previous.includes(',') &&
      (inputType?.startsWith('delete') || (inputType === 'insertText' && data !== null && /^\d$/.test(data)) || singleEdit);
    const candidate = regroup ? typed.replaceAll(',', '') : typed;
    if (amountError(candidate, allowNegative, maxDecimals)) {
      setInvalid(typed);
      caret.current = null;
      if (value !== '') onChange('');
      return;
    }
    setInvalid(undefined);
    const before = typed.slice(0, at).replaceAll(',', '');
    const raw = candidate.replaceAll(',', '');
    // Put the caret back after the same number of digits it followed.
    const shown = group(raw);
    let seen = 0;
    let pos = 0;
    while (pos < shown.length && seen < before.length) {
      if (shown[pos] !== ',') seen += 1;
      pos += 1;
    }
    caret.current = pos;
    onChange(raw);
  }

  if (value === null) {
    return (
      <div className={cx('psl-field', fieldClassName)}>
        <FieldLabel id={ids.label} label={label} optional={optional} hidden={hideLabel} />
        <span className="psl-input is-readonly" role="group" aria-labelledby={ids.label} aria-describedby={ids.describedBy}>
          <span className="psl-unknown">Unknown</span>
        </span>
        <FieldMessage id={ids.message} hint={hint} error={error} />
        {allowUnknown && !readOnly && !disabled && (
          <span>
            <Button kind="text" size="sm" className="cmp-under" onClick={() => onChange('')}>
              Enter the amount
            </Button>
          </span>
        )}
      </div>
    );
  }

  return (
    <div className={cx('psl-field', fieldClassName)}>
      <FieldLabel htmlFor={ids.control} id={ids.label} label={label} optional={optional} hidden={hideLabel} />
      <span className={cx('psl-input psl-input--money cmp-wrapped', error && 'is-error', readOnly && 'is-readonly', disabled && 'is-disabled')}>
        <span className="psl-affix" aria-hidden="true">
          {currency === 'NGN' ? '₦' : currency}
        </span>
        <input
          ref={input}
          id={ids.control}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          value={invalid ?? group(value)}
          readOnly={readOnly}
          disabled={disabled}
          placeholder={placeholder}
          aria-invalid={error ? true : undefined}
          aria-describedby={ids.describedBy}
          onChange={change}
        />
      </span>
      <FieldMessage id={ids.message} hint={hint} error={error} />
      {allowUnknown && !readOnly && !disabled && (
        <span>
          <Button kind="text" size="sm" className="cmp-under" onClick={() => onChange(null)}>
            Mark as unknown
          </Button>
        </span>
      )}
    </div>
  );
}

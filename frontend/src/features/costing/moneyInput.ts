// 7 Dec 2026 (design engineer: "the commas should be in each amount box"): every ₦ input on the Costing line and the Setup costing rule
// shows thousands separators as the person types (150,000), while the value kept and sent stays a plain number ("150000"). The caret
// stays after the same digit it was after, so typing in the middle of an amount does not jump to the end.
import { useLayoutEffect, useRef, type ChangeEvent } from 'react';

/** What was typed as a plain amount: digits and one decimal point with at most two decimals ("1,50a0.505" → "1500.50"). */
export function plainMoney(raw: string): string {
  const s = raw.replace(/[^\d.]/g, '');
  const dot = s.indexOf('.');
  return dot < 0 ? s : s.slice(0, dot + 1) + s.slice(dot + 1).replace(/\./g, '').slice(0, 2);
}

/** A plain amount grouped for reading ("150000.5" → "150,000.5"); empty stays empty. */
export function groupMoney(plain: string): string {
  if (!plain) return '';
  const [whole, ...rest] = plain.split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return rest.length > 0 ? `${grouped}.${rest[0]}` : grouped;
}

const counted = (text: string) => (text.match(/[\d.]/g) ?? []).length;

/** The caret position in `shown` after `count` digits (or the decimal point). */
export function caretAfter(shown: string, count: number): number {
  let seen = 0;
  for (let i = 0; i < shown.length; i += 1) {
    if (seen === count) return i;
    if (/[\d.]/.test(shown[i])) seen += 1;
  }
  return shown.length;
}

/** The props for an amount input: grouped on screen, plain to `onChange`, with the caret kept in place. Spread onto an input or a TextField. */
export function useMoneyInput(value: string, onChange: (plain: string) => void) {
  const ref = useRef<HTMLInputElement | null>(null);
  const caret = useRef<number | null>(null);
  const shown = groupMoney(plainMoney(value));
  useLayoutEffect(() => {
    const el = ref.current;
    const at = caret.current;
    if (!el || at === null) return;
    caret.current = null;
    if (el.ownerDocument.activeElement !== el) return;
    const pos = caretAfter(el.value, at);
    el.setSelectionRange(pos, pos);
  });
  return {
    ref,
    value: shown,
    inputMode: 'decimal' as const,
    onChange: (e: ChangeEvent<HTMLInputElement>) => {
      const raw = e.target.value;
      caret.current = counted(raw.slice(0, e.target.selectionStart ?? raw.length));
      onChange(plainMoney(raw));
    },
  };
}

'use client';

// 7 Dec 2026 (CON-SP-F, "Live receipt"): the one layout every station of a line uses. On the left the station's work (Tola's proposal as
// editable rows); on the right a receipt that updates live and holds the one primary action, with the reason beside it while the
// action is not yet possible. On a phone the receipt follows the work. Buttons never wrap their text; rows wrap instead.
import { createContext, useCallback, useContext, useId, useState, type ReactNode } from 'react';

import { Button, useIsPhone } from '@/components';

import { MoneyValidity } from '@/components/MoneyField';
import './station-layout.css';

const InvalidAmounts = createContext(false);

/** What the page's last press could not do: drawn as one line under the receipt's button (7 Dec 2026: never a card on the page). */
export const ReceiptProblem = createContext<ReactNode>(null);

export type ReceiptLine = { key: string; label: ReactNode; value: ReactNode; strong?: boolean; sub?: ReactNode };

export function ReceiptLines({ lines }: { lines: ReceiptLine[] }) {
  return (
    <ul className="sl-receipt__lines">
      {lines.map((l) => (
        <li key={l.key} className={l.strong ? 'sl-receipt__line sl-receipt__line--total' : 'sl-receipt__line'}>
          <span>{l.label}</span>
          <span className="sl-receipt__value">{l.value}</span>
          {l.sub && <p className="sl-receipt__sub">{l.sub}</p>}
        </li>
      ))}
    </ul>
  );
}

export type PrimaryAction = {
  label: string;
  onClick: () => void;
  /** Why it cannot be pressed yet, in words; null when it can. */
  reason: string | null;
  busy?: boolean;
  busyLabel?: string;
  /** Held while another of the page's writes is on its way (the pressed button shows its own loader; no words are added). */
  disabled?: boolean;
  kind?: 'primary' | 'secondary' | 'reject';
  /** The accessible name when the visible label alone is not enough. */
  ariaLabel?: string;
};

/** The receipt: a dark heading strip, the live lines, then in its own section the one primary action in full width (with why it cannot be pressed under it),
 *  the quiet note, the "back to Tola's" link and the REFERENCE links. `more` are the station's other buttons (Return, Refuse). */
export function Receipt({ title = 'Updates as you change', lines, children, action, more, note, back, reference, summary, problem, lead, held, card }: { /** 7 Dec 2026 (bid outcome board): the reason the button is off, as an amber note above it (not a red line under it). */ held?: boolean; /** On a phone: the receipt is one plain card (a label, the lines) and the note sits under the sticky button, as the phone board draws it. */ card?: boolean; /** The phone's sticky bar: the key total beside the button (label, figure, and what sits at the right). */ summary?: { label: ReactNode; value: ReactNode; side?: ReactNode }; title?: string; lines?: ReceiptLine[]; children?: ReactNode; action?: PrimaryAction; more?: PrimaryAction[]; note?: ReactNode; back?: ReactNode; reference?: ReactNode; /** Drawn above the lines (the board's INTERNAL tag). */ lead?: ReactNode; /** 7 Dec 2026: what a press could not do, one line under the button (never a card on the page). */ problem?: ReactNode }) {
  const id = useId();
  const pageProblem = useContext(ReceiptProblem);
  problem = problem ?? pageProblem;
  const invalid = useContext(InvalidAmounts);
  const buttons = [...(action ? [action] : []), ...(more ?? [])].map(a =>
    invalid ? { ...a, reason: 'Correct the invalid amount before continuing.' } : a);
  const reasons = [...new Set(buttons.map((a) => a.reason).filter((r): r is string => r !== null))];
  const describedBy = reasons.length > 0 ? `${id}-reason` : undefined;
  const phone = useIsPhone();
  const buttonEls = buttons.map((a) => (
    <Button key={a.label} block aria-label={a.ariaLabel} aria-describedby={a.reason !== null ? describedBy : undefined} kind={a.kind ?? 'primary'} disabled={a.reason !== null || a.busy || a.disabled} busy={a.busy} busyLabel={a.busyLabel} onClick={a.onClick}>
      {a.label}
    </Button>
  ));
  const reasonLine = reasons.length > 0 && (
    <p id={`${id}-reason`} className={held ? 'sl-receipt__reason sl-receipt__reason--held' : 'sl-receipt__reason'}>
      {reasons.join(' ')}
    </p>
  );
  const reasonEl = (reasons.length > 0 || problem) && (
    <>
      {!held && reasonLine}
      {problem && (
        <p className="sl-receipt__reason" role="alert">
          {problem}
        </p>
      )}
    </>
  );
  return (
    <>
      <aside className={card && phone ? 'sl-receipt sl-receipt--card' : 'sl-receipt'} aria-label="Receipt">
        {card && phone ? <p className="sl-label">{title}</p> : <h3 className="sl-receipt__head">{title}</h3>}
        <div className="sl-receipt__body">
          {lead}
          {lines && <ReceiptLines lines={lines} />}
          {children}
        </div>
        {!(card && phone) && (buttons.length > 0 || note || back || reference || problem) && (
          <div className="sl-receipt__foot">
            {!phone && held && reasonLine}
            {!phone && (buttons.length > 1 ? <div className="sl-receipt__buttons">{buttonEls}</div> : buttonEls)}
            {!phone && reasonEl}
            {note && <p className="sl-receipt__note">{note}</p>}
            {back}
            {reference}
          </div>
        )}
      </aside>
      {phone && buttons.length > 0 && (
        // the phone's bar: sticky at the bottom of the page while the station is on screen, with the key total beside the button
        <div className="sl-sticky" role="region" aria-label="Your action">
          {summary && (
            <div className="sl-sticky__sum">
              <span>
                <span className="sl-label">{summary.label}</span>
                <strong className="sl-sticky__value">{summary.value}</strong>
              </span>
              {summary.side && <span className="sl-sticky__side">{summary.side}</span>}
            </div>
          )}
          {held && reasonLine}
          {buttonEls}
          {reasonEl}
          {card && note && <p className="sl-receipt__note">{note}</p>}
        </div>
      )}
    </>
  );
}

/** The work on the left, the receipt on the right. */
export function StationLayout({ id, label, title, badge, work, receipt, cards }: { id?: string; label: string; title: ReactNode; badge?: ReactNode; work: ReactNode; receipt: ReactNode; /** On a phone the work is separate cards, with no frame or title bar of its own (the bid outcome board). */ cards?: boolean }) {
  const [invalid, setInvalid] = useState<Set<string>>(() => new Set());
  const report = useCallback((id: string, bad: boolean) => setInvalid(previous => {
    if (previous.has(id) === bad) return previous;
    const next = new Set(previous);
    if (bad) next.add(id);
    else next.delete(id);
    return next;
  }), []);
  return (
    <MoneyValidity.Provider value={report}>
    <InvalidAmounts.Provider value={invalid.size > 0}>
    <div className={cards ? 'sl sl--cards' : 'sl'} id={id}>
      <section className="sl-work" aria-label={label}>
        <div className="sl-work__head">
          <h3 className="sl-work__title">{title}</h3>
          {badge}
        </div>
        <div className="sl-work__body">{work}</div>
      </section>
      {receipt}
    </div>
    </InvalidAmounts.Provider>
    </MoneyValidity.Provider>
  );
}

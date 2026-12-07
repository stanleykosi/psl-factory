'use client';

// 7 Dec 2026 (CON-SP-F, "Live receipt"): the one layout every station of a line uses. On the left the station's work (Tola's proposal as
// editable rows); on the right a receipt that updates live and holds the one primary action, with the reason beside it while the
// action is not yet possible. On a phone the receipt follows the work. Buttons never wrap their text; rows wrap instead.
import { useId, type ReactNode } from 'react';

import { Button, useIsPhone } from '@/components';

import './station-layout.css';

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
  kind?: 'primary' | 'secondary' | 'reject';
  /** The accessible name when the visible label alone is not enough. */
  ariaLabel?: string;
};

/** The receipt: a dark heading strip, the live lines, then in its own section the one primary action in full width (with why it cannot be pressed under it),
 *  the quiet note, the "back to Tola's" link and the REFERENCE links. `more` are the station's other buttons (Return, Refuse). */
export function Receipt({ title = 'Updates as you change', lines, children, action, more, note, back, reference, summary }: { /** The phone's sticky bar: the key total beside the button (label, figure, and what sits at the right). */ summary?: { label: ReactNode; value: ReactNode; side?: ReactNode }; title?: string; lines?: ReceiptLine[]; children?: ReactNode; action?: PrimaryAction; more?: PrimaryAction[]; note?: ReactNode; back?: ReactNode; reference?: ReactNode }) {
  const id = useId();
  const buttons = [...(action ? [action] : []), ...(more ?? [])];
  const reasons = [...new Set(buttons.map((a) => a.reason).filter((r): r is string => r !== null))];
  const describedBy = reasons.length > 0 ? `${id}-reason` : undefined;
  const phone = useIsPhone();
  const buttonEls = buttons.map((a) => (
    <Button key={a.label} block aria-label={a.ariaLabel} aria-describedby={a.reason !== null ? describedBy : undefined} kind={a.kind ?? 'primary'} disabled={a.reason !== null || a.busy} busy={a.busy} busyLabel={a.busyLabel} onClick={a.onClick}>
      {a.label}
    </Button>
  ));
  const reasonEl = reasons.length > 0 && (
    <p id={`${id}-reason`} className="sl-receipt__reason">
      {reasons.join(' ')}
    </p>
  );
  return (
    <>
      <aside className="sl-receipt" aria-label="Receipt">
        <h3 className="sl-receipt__head">{title}</h3>
        <div className="sl-receipt__body">
          {lines && <ReceiptLines lines={lines} />}
          {children}
        </div>
        {(buttons.length > 0 || note || back || reference) && (
          <div className="sl-receipt__foot">
            {!phone && buttonEls}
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
          {buttonEls}
          {reasonEl}
        </div>
      )}
    </>
  );
}

/** The work on the left, the receipt on the right. */
export function StationLayout({ id, label, title, badge, work, receipt }: { id?: string; label: string; title: ReactNode; badge?: ReactNode; work: ReactNode; receipt: ReactNode }) {
  return (
    <div className="sl" id={id}>
      <section className="sl-work" aria-label={label}>
        <div className="sl-work__head">
          <h3 className="sl-work__title">{title}</h3>
          {badge}
        </div>
        <div className="sl-work__body">{work}</div>
      </section>
      {receipt}
    </div>
  );
}

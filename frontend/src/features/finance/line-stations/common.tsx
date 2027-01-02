'use client';
/* eslint-disable no-restricted-syntax -- the boards draw compact one-line controls (labelled by aria-label) that the shared fields, which always show a label above, cannot draw */

// 14 Dec 2026 (FL4 Fixed assets, FL5 Schedules, FL8 Cash forecast boards): the pieces the three Finance lines' station pages share. They sit on
// the PM lines' rows (features/stations/rows) and the Costing line's layout (work-item/live/StationLayout): Chidi's title, the grey band with a
// count, a plain fact line, the working state's steps, the chain of who does what, the "PSL to confirm" box and the decision fields. Nothing
// here decides who may act or works out a figure: the line's read does, and the words are the read's.
import { useId, useState, type ReactNode } from 'react';

import { AgentAvatar, Select, Tag, TextArea, type SelectOption } from '@/components';
import { naira as nairaOf } from '@/features/finance/naira';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { PrimaryAction } from '@/features/work-item/live/StationLayout';

import './line-stations.css';

export const PSL_TO_CONFIRM = 'PSL to confirm';
export const UNKNOWN = 'Unknown';
export const NOTE_LIMIT = 4000;
export const LOCKED = 'Check the page before trying again.';

/** "₦96,300,000"; Unknown when the read has no figure (never 0). */
export const naira = (amount: string | null | undefined) => nairaOf(amount, UNKNOWN);

/** "₦96.3M" for a summary panel: the digits are cut from the exact string, never worked out as a float. */
export function millions(amount: string | null | undefined): string {
  if (amount == null || !/^-?\d+(\.\d+)?$/.test(amount)) return UNKNOWN;
  const negative = amount.startsWith('-');
  const [whole] = (negative ? amount.slice(1) : amount).split('.');
  const tenths = (BigInt(whole) + 50000n) / 100000n;
  return `${negative && tenths > 0n ? '−' : ''}₦${tenths / 10n}.${tenths % 10n}M`;
}

/** "4 Dec", "4 Dec 09:40". */
export const when = (at: string) => {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return UNKNOWN;
  const day = d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  return `${day} ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`;
};
export const dayOf = (at: string) => when(at).slice(0, -6);

export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The station title with Chidi's face: the agent's own work, ready to change. */
export const chidi = (title: ReactNode, working = false) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} working={working} />
    {title}
  </span>
);
export const plain = (title: ReactNode) => <span className="sl-work__who">{title}</span>;

/** A fact line: a bold lead, then the words under it; `children` sits at the right. */
export function Fact({ lead, children, tone, mark }: { lead: ReactNode; children?: ReactNode; tone?: 'held' | 'done'; mark?: ReactNode }) {
  return (
    <div className={tone === 'held' ? 'st-line st-line--held' : 'st-line'}>
      {mark && <span className={tone === 'held' ? 'st-line__mark st-line__mark--held' : 'st-line__mark'}>{mark}</span>}
      <span className="st-line__body">{lead}</span>
      {children}
    </div>
  );
}

/** Chidi's one-paragraph hand-over under the station title ("Bisi, here are the 13 weeks as Chidi sees them."). */
export function Handover({ lead, children }: { lead: ReactNode; children?: ReactNode }) {
  return (
    <div className="fls-hand">
      <p className="fls-hand__lead">{lead}</p>
      {children && <p>{children}</p>}
    </div>
  );
}

/** A small table of read-only figures: a header row and rows of cells, the last column right-aligned. With `stack`, a phone shows each row
 *  as a small card with its headings beside the figures. */
export function Figures({ label, head, rows, foot, stack = false }: { label: string; head: string[]; rows: ReactNode[][]; foot?: ReactNode[]; stack?: boolean }) {
  return (
    // A table wider than a phone scrolls inside this box, never the page.
    <div className="fls-figures">
      <table className={`fls-table${stack ? ' fls-table--stack' : ''}`} aria-label={label}>
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={h} scope="col" className={i === 0 ? undefined : 'fls-num'}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r}>
              {row.map((cell, i) => (i === 0 ? <th key={i} scope="row">{cell}</th> : <td key={i} className="fls-num" data-label={head[i]}>{cell}</td>))}
            </tr>
          ))}
        </tbody>
        {foot && (
          <tfoot>
            <tr>
              {foot.map((cell, i) => (i === 0 ? <th key={i} scope="row">{cell}</th> : <td key={i} className="fls-num">{cell}</td>))}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}

/** The "PSL TO CONFIRM · n" box of a receipt: each item says what, and that it is not confirmed. */
export function ToConfirm({ items }: { items: { what: string; state: string }[] }) {
  if (items.length === 0) return null;
  return (
    <div className="fls-confirm" role="group" aria-label={`${PSL_TO_CONFIRM}, ${items.length}`}>
      <p className="sl-label">
        {PSL_TO_CONFIRM} · {items.length}
      </p>
      <ul>
        {items.map((i) => (
          <li key={i.what}>
            <strong>{i.what}</strong>
            <span>{i.state}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export type Step = { text: string; detail?: string; state: 'Done' | 'Working' | 'Not yet'; /** The board's own word for the state, when it differs. */ says?: string };

/** The working state's step list: what the factory or Chidi is doing, each Done, Working or Not yet. */
export function Steps({ label, steps }: { label: string; steps: Step[] }) {
  return (
    <ol className="fls-steps" aria-label={label}>
      {steps.map((s) => (
        <li key={s.text} data-state={s.state}>
          <span className="fls-steps__mark" aria-hidden="true">
            {s.state === 'Done' ? '✓' : ''}
          </span>
          <span className="fls-steps__body">
            <strong>{s.text}</strong>
            {s.detail && <small>{s.detail}</small>}
          </span>
          <span className="fls-steps__state">{s.says ?? s.state}</span>
        </li>
      ))}
    </ol>
  );
}

export type ChainRow = { key: string; mark: 'done' | 'you' | 'next'; who: ReactNode; what: ReactNode };

/** "Who does what" in a decision's receipt: done ✓, the reader's turn ●, what comes next. */
export function Chain({ rows }: { rows: ChainRow[] }) {
  return (
    <ol className="sl-chain fls-chain" aria-label="Who does what">
      {rows.map((r) => (
        <li key={r.key} className={r.mark === 'you' ? 'sl-chain__row sl-chain__row--you' : 'sl-chain__row'}>
          <span className={r.mark === 'done' ? 'sl-chain__dot sl-chain__dot--done' : 'sl-chain__dot'} aria-hidden="true">
            {r.mark === 'done' ? '✓' : r.mark === 'you' ? '●' : '·'}
          </span>
          <span className="fls-chain__text">
            <strong>{r.who}</strong>
            <small>{r.what}</small>
          </span>
        </li>
      ))}
    </ol>
  );
}

/** The decision's two fields: the reason (needed only to send it back) and the evidence the server asks for. */
export function useDecision() {
  const [note, setNote] = useState('');
  const [evidence, setEvidence] = useState<string | undefined>();
  return { note, setNote, evidence, setEvidence, reset: () => (setNote(''), setEvidence(undefined)) };
}

export function DecisionFields({ decision, evidence, attached = null, reasonLabel = 'Reason, needed only if you send it back', disabled = false }: { decision: ReturnType<typeof useDecision>; evidence: SelectOption[]; attached?: string | null; reasonLabel?: string; disabled?: boolean }) {
  const id = useId();
  return (
    <section className="fls-decide" aria-label="Your decision">
      <TextArea label={reasonLabel} limit={NOTE_LIMIT} value={decision.note} onChange={(e) => decision.setNote(e.target.value)} disabled={disabled} />
      {attached ? (
        <p className="st-foot">Attached for you: {attached}.</p>
      ) : evidence.length > 0 ? (
        <Select label="Evidence for this decision" placeholder="Choose the evidence" options={evidence} value={decision.evidence} onChange={decision.setEvidence} disabled={disabled} />
      ) : (
        <p id={id} className="st-foot">
          There is no evidence on file to attach to a decision yet.
        </p>
      )}
    </section>
  );
}

/** One line of a station's footnote: what Chidi does and what stays with the person. */
export const Foot = ({ children }: { children: ReactNode }) => <p className="st-foot">{children}</p>;

/** DONE, YOUR TURN, WAITING in a station's work head. */
export const turnTag = (done: boolean, mine: boolean) => <Tag tone={done ? 'done' : mine ? 'person' : 'waiting'}>{done ? 'DONE' : mine ? 'YOUR TURN' : 'WAITING'}</Tag>;

type SendLike = { run: (c: CommandDescriptor, inputs?: Record<string, unknown>) => Promise<string>; lockedReason: (id: string) => string | null; busy: boolean; refreshing?: boolean; pending: string | null };

/** One receipt button: off, with its reason, while the command is held, another write of the line is locked or the form is not complete; the pressed one shows its loader. */
export function buildAction(send: SendLike, ids: string[], pressed: string, setPressed: (label: string) => void, c: CommandDescriptor, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction {
  const locked = ids.some((id) => send.lockedReason(id) !== null);
  return {
    label,
    kind,
    reason: c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? LOCKED : null) ?? held ?? (send.refreshing && send.pending === null ? 'Checking for the latest record…' : null),
    busy: send.pending === c.id && pressed === label && !send.lockedReason(c.id),
    busyLabel: 'Working…',
    disabled: send.busy,
    onClick: () => {
      setPressed(label);
      onClick();
    },
  };
}

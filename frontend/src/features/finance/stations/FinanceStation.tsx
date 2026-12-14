'use client';

// 14 Dec 2026 (FL6 Payroll costs and FL7 Business-unit report boards): the pieces both Finance lines' stations share on top of the
// Costing station layout: Chidi's title, the working steps, the amounts, the "PSL to confirm" mark, the decide block (what was decided,
// then the reason and Approve or Return) and the press that sends one command and says what could not be done.
import { useId, useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, formatAmount, UNKNOWN } from '@/components';
import type { CommandDescriptor, LineContext } from '@/features/workspace/adapter';
import type { LiveWorkItem } from '@/api/types';
import type { ApiError } from '@/api/errors';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import type { PrimaryAction, ReceiptLine } from '@/features/work-item/live/StationLayout';

import './finance-stations.css';

export const PSL_TO_CONFIRM = 'PSL to confirm';
export const NOTE_LIMIT = 2000;

/** ₦ and the amount, or null when the value is unknown (never 0). */
export function naira(value: string | null | undefined): string | null {
  const shown = formatAmount(value, { sign: false });
  return shown === UNKNOWN ? null : `₦${shown}`;
}

/** An amount in a row: the figure, or "Unknown" in plain words. */
export function Money({ value }: { value: string | null | undefined }) {
  const shown = naira(value);
  return shown === null ? <span className="fs-unknown">Unknown</span> : <span className="fs-money">{shown}</span>;
}

/** Whole millions to one place ("₦11.9M"), for the summary panel; null when unknown. */
export function millions(value: string | null | undefined): string | null {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value.replace(/,/g, ''));
  return Number.isFinite(n) ? `₦${(n / 1_000_000).toFixed(1)}M` : null;
}

export const PslMark = () => <span className="st-note">{PSL_TO_CONFIRM}</span>;

export const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} />
    {title}
  </span>
);

export type Step = { label: string; detail: string; state: 'done' | 'doing' | 'todo' };

/** Chidi is working: the step list with ticks (the "Reading the files" board). */
export function Steps({ steps }: { steps: Step[] }) {
  return (
    <ol className="fs-steps">
      {steps.map((s) => (
        <li key={s.label} className={`fs-step fs-step--${s.state}`}>
          <i aria-hidden="true">{s.state === 'done' ? '✓' : s.state === 'doing' ? '…' : ''}</i>
          <span>
            <strong>{s.label}</strong>
            <small>{s.detail}</small>
          </span>
          <em>{s.state === 'done' ? 'Done' : s.state === 'doing' ? 'In progress' : 'Not yet'}</em>
        </li>
      ))}
    </ol>
  );
}

/** One line of a record: a mark, who and what, and when. */
export function Line({ mark, title, detail, when, tone }: { mark: string; title: ReactNode; detail?: ReactNode; when?: string | null; tone?: 'held' }) {
  return (
    <div className="st-line">
      <span className={tone === 'held' ? 'st-line__mark st-line__mark--held' : 'st-line__mark'} aria-hidden="true">
        {mark}
      </span>
      <span className="st-line__body">
        <strong>{title}</strong>
        {detail && <span>{detail}</span>}
      </span>
      {when && <span className="st-line__when">{when}</span>}
    </div>
  );
}

export const Plain = ({ children }: { children: ReactNode }) => <p className="fs-plain">{children}</p>;

export const Reference = ({ children }: { children: ReactNode }) => <div className="fs-ref">{children}</div>;

/** One command, sent once. A failed press says why under the button; the page is re-read before anything is called done. */
export function useStationSend(ctx: LineContext, reload: () => Promise<LiveWorkItem | null>, onAccessLost: (error: ApiError) => void) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const problem = send.notice?.kind === 'error' ? send.notice.text : null;
  return { send, problem };
}

export function press(send: ReturnType<typeof useWorkCommand>, command: CommandDescriptor | undefined, label: string, reason: string | null, inputs: Record<string, unknown> = {}, kind: PrimaryAction['kind'] = 'primary'): PrimaryAction | undefined {
  if (!command) return undefined;
  const blocked = reason ?? command.disabledReason ?? send.lockedReason(command.id);
  return { label, reason: blocked, busy: send.pending === command.id, disabled: send.busy, kind, onClick: () => void send.run(command, inputs) };
}

/** The reason box and the person's own words for a return; Approve and Return are the receipt's buttons. */
export function ReasonBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  const id = useId();
  return (
    <div className="fs-reason">
      <label htmlFor={id} className="sl-label">
        Reason, needed only if you send it back
      </label>
      <textarea id={id} className="psl-input fs-reason__box" rows={3} maxLength={NOTE_LIMIT} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

export function useReason() {
  const [note, setNote] = useState('');
  return { note, setNote, trimmed: note.trim() };
}

export const Problem = ({ text }: { text: string | null }) => (text ? <Callout kind="problem">{text}</Callout> : null);

export const line = (key: string, label: ReactNode, value: ReactNode, strong = false): ReceiptLine => ({ key, label, value, strong });

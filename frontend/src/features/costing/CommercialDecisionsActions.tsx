'use client';

// 5 Dec 2026: the commercial approval in its turn (PM, then PMO Lead, then Finance, then CEO) and the PMO Lead's SOW review, drawn under the
// approvals. Only a row the read says the person may decide gets buttons; the others are words. Results come from the re-read.
// 7 Dec 2026 (CON-SP-F, "Live receipt"): the Approvals and SOW review stations in the shared station layout. On the left what is being approved
// (read only) and the approvals in their turn; on the right the note and the buttons. A station that is not the one on screen draws nothing here.
import { useState } from 'react';

import { buttonClass, Tag, TextArea, useToastWhen } from '@/components';
import { Receipt, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { approvalLine, IDS, myTurn, NOTE_LIMIT, noteHeld, VERDICT_WORDS, type Decisions, type Verdict } from './commercialDecisions';
import { amountOf, naira } from './receipt';
import { ReferenceRow } from './ReferenceDrawer';
import { stationFormId, useViewedStation } from './stationPage';
import { useStationReads } from './stationReads';

const VERDICTS: Verdict[] = ['approve', 'return', 'reject'];
const SECTIONS = ['Cover', 'Overview', 'Objectives', 'Design deliverables', 'Development deliverables', 'Core modules', 'Timeline', 'Pricing & billing', 'Communication & governance', 'Out of scope', 'Client acknowledgement', 'Prepared by'];

export function CommercialDecisionsActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<Decisions>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const [note, setNote] = useState('');
  const decide = commands.find((c) => c.id === IDS.decide);
  const review = commands.find((c) => c.id === IDS.review);
  const turn = myTurn(d);
  const station = viewed ?? (decide ? 'approvals' : review ? 'review' : null);
  const reads = useStationReads(ctx.workId, d.expected_revision, station ?? '');
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  if (station !== 'approvals' && station !== 'review') return null;
  const press = async (command: NonNullable<typeof decide>, verdict: Verdict) => {
    if (noteHeld(note) !== null) return;
    if ((await send.run(command, { verdict, note: note.trim() })) === 'sent') setNote('');
  };
  const actions = (command: NonNullable<typeof decide> | undefined, what: string): PrimaryAction[] =>
    command
      ? VERDICTS.filter((v) => d.verdicts.includes(v)).map((verdict) => ({
          label: VERDICT_WORDS[verdict],
          ariaLabel: `${VERDICT_WORDS[verdict]}: ${what}`,
          kind: verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary',
          reason: command.disabledReason ?? send.lockedReason(command.id) ?? noteHeld(note) ?? (send.busy ? 'Working…' : null),
          busy: send.pending === command.id,
          busyLabel: 'Working…',
          onClick: () => void press(command, verdict),
        }))
      : [];
  const command = station === 'approvals' ? decide : review;
  const what = station === 'approvals' ? `${turn?.role ?? ''} approval` : 'SOW review';
  const [first, ...rest] = actions(station === 'approvals' && turn ? decide : station === 'review' && !decide ? review : undefined, what);
  const sow = reads.sow;
  const f = reads.figures?.figures_visible ? reads.figures.standard : null;
  const price = f?.price_before ?? sow?.total ?? null;
  const split = sow?.split ? sow.split.billing_stages.map((s) => s.percent).join(' / ') : 'Not proposed';
  const weeks = sow?.estimates?.indicative_weeks;
  const pdf = station === 'review' && d.document_version_id !== null ? `/api/v1/work/${ctx.workId}/sow/pdf` : null;
  const pdfLink = pdf && (
    <a className={buttonClass('secondary')} href={pdf} download>
      Download PDF
    </a>
  );
  const waiting = d.approvals.find((row) => row.status === 'waiting');
  const noteField = command && (first || rest.length > 0) && (
    <TextArea label="Note" limit={NOTE_LIMIT} hint={station === 'approvals' ? 'Needed to return or refuse' : undefined} value={note} onChange={(e) => setNote(e.target.value)} />
  );

  return (
    <div id={stationFormId('approvals')}>
      {station === 'approvals' ? (
        <StationLayout
          label="Your decision"
          title={command && turn ? `Your approval as ${turn.role}` : 'What is being approved · read only'}
          badge={waiting && <Tag tone="person">{`${waiting.role.toUpperCase()} · ${waiting.can_decide ? 'YOUR TURN' : 'WAITING'}`}</Tag>}
          work={
            <>
              <ul className="sl-table" aria-label="What is being approved">
                <li className="sl-table__row"><span>Price · Standard</span><span>{naira(amountOf(price))}</span></li>
                <li className="sl-table__row"><span>Billing split</span><span>{split}</span></li>
                {f?.project_cost && <li className="sl-table__row"><span>Total cost · internal</span><span>{naira(amountOf(f.project_cost))}</span></li>}
                {f?.margin_percent && <li className="sl-table__row"><span>Margin on cost</span><span>{`${f.margin_percent}%`}</span></li>}
                {weeks ? <li className="sl-table__row"><span>Length</span><span>{`≈ ${weeks} weeks`}</span></li> : null}
              </ul>
              <ul className="sl-table" aria-label="Approvals in turn">
                {d.approvals.map((row) => (
                  <li key={row.role} className="sl-table__row">
                    <span>{row.role}</span>
                    <span>{approvalLine(row, d.approvals)}</span>
                  </li>
                ))}
              </ul>
            </>
          }
          receipt={
            <Receipt title="Your decision" reference={<ReferenceRow keys={['estimate', 'rule']} />} action={first} more={rest} note={command ? 'Records your name and the time. Return and Refuse need your reason in the note.' : 'Waiting for the approver. Nothing is needed from you.'}>
              {noteField}
            </Receipt>
          }
        />
      ) : (
        <StationLayout
          label="Review the SOW"
          title="Tola’s SOW draft · open any section"
          badge={<Tag tone="neutral">{`${SECTIONS.length} SECTIONS`}</Tag>}
          work={
            <>
              <ul className="sl-table" aria-label="Sections in PSL’s SOW layout">
                {SECTIONS.map((name, n) => (
                  <li key={name} className="sl-table__row">
                    <span>{`${String(n + 1).padStart(2, '0')} ${name}`}</span>
                  </li>
                ))}
              </ul>
              {pdfLink && <p className="wr-hint">The PDF is the SOW exactly as the client will receive it.</p>}
            </>
          }
          receipt={
            <Receipt
              title="SOW review · what the client will see"
              lines={[
                { key: 'price', label: 'Price', value: sow?.total ?? 'Unknown' },
                { key: 'billing', label: 'Billing', value: split },
                { key: 'len', label: 'Length', value: weeks ? `≈ ${weeks} weeks` : 'Not entered' },
              ]}
              action={first}
              more={rest}
              reference={<ReferenceRow keys={['bid', 'rule', 'approvals']} />}
              note="Internal figures (cost, contingency, margin) never reach the client. Records your name and the time."
            >
              {pdfLink}
              {noteField}
            </Receipt>
          }
        />
      )}
    </div>
  );
}

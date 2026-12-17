'use client';

// 15 Dec 2026 (FL3 board 3b, Sent back): the reviewer's return note, who sent it back and when, what it asks to change, and what stays as it
// was sent. Chidi does not rewrite the note into changes: the note is the reviewer's own words. Sending it for review again is the corrected
// file the older controls below this page offer; this page only says where it stands.
import type { ReactNode } from 'react';

import { Tag, formatDayTime } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { Receipt, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { NOT_YET, type Back } from './model';
import { chidi, NOT_POSTED } from './parts';

const PARTS: Record<string, string> = { source: 'Trial-balance source', mapping: 'Mapping rules', allocation: 'Allocation rules', formula: 'Formula rules', adjustment: 'Reporting adjustments', output: 'Prepared output' };

export function SentBack({ r, phone, references, problem }: { r: Back; phone: boolean; references: ReactNode; problem: ReactNode }) {
  const s = r.stations;
  const back = s?.returned;
  if (!s || !back) return null;
  const mine = r.work.correction !== null || r.work.can_reassess;
  const rejected = back.verdict === 'reject';
  const lines: ReceiptLine[] = [
    { key: 'prepared', label: 'Prepared by', value: s.records.lineup?.by ?? NOT_YET, sub: s.records.lineup ? `Sent · ${formatDayTime(s.records.lineup.at)}` : undefined },
    { key: 'reviewer', label: 'Finance reviewer', value: back.by, sub: `${rejected ? 'Rejected it' : 'Sent it back'} · ${formatDayTime(back.at)}` },
    { key: 'next', label: 'Next', value: mine ? 'Your change is needed' : 'The preparer changes it', sub: 'Then the reviewer reviews it again' },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'Never from here' },
  ];
  return (
    <StationLayout
      id="station-accounting"
      label="Review"
      title={chidi(phone ? <span><strong>Sent back.</strong> Change what was asked</span> : 'Sent back by the reviewer · change what was asked')}
      badge={mine ? <Tag tone="person">SENT BACK · YOUR TURN</Tag> : <Tag tone="waiting">SENT BACK</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            {back.by} {rejected ? 'rejected' : 'sent back'} the accounts on {formatDayTime(back.at)}.
          </p>
          <ColHead title="The reviewer’s note" note={back.by} />
          <FieldRow label={PARTS[back.part] ?? 'The accounts'} why="This is the reviewer’s own note, as she wrote it. Chidi does not turn it into changes: you decide what to change, and the reviewer checks it again.">
            <RowText label="Reviewer’s note">{back.note.trim() === '' ? 'No reason was written.' : `“${back.note}”`}</RowText>
          </FieldRow>
          <ColHead title="Nothing else changes" note="Everything else stays as you sent it" />
          <FieldRow label="Line up">
            <RowText label="Line up">{s.records.lineup ? `Sent by ${s.records.lineup.by}, ${formatDayTime(s.records.lineup.at)}` : NOT_YET}</RowText>
          </FieldRow>
          <FieldRow label="Adjustments">
            <RowText label="Adjustments">{s.records.adjustments ? `Saved by ${s.records.adjustments.by}, ${formatDayTime(s.records.adjustments.at)}` : 'Not saved yet'}</RowText>
          </FieldRow>
          <p className="st-foot">{mine ? 'To send it for review again, add the corrected file below. It goes back to the reviewer.' : 'The person who prepared the accounts changes it and sends it again.'}</p>
        </>
      }
      receipt={<Receipt title="Sent back · what you need to do" lines={lines} card={phone} problem={problem} note="Nothing is posted to QuickBooks." reference={references} />}
    />
  );
}

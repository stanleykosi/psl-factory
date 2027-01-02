'use client';

// 14 Dec 2026 (FL2 Ledger boards): the ledger line's work page, one station on screen at a time. Check a transaction: Chidi's read of the
// supplied reference, with the one block only the person can fill in (what they saw in QuickBooks, with proof), then "Confirm what I saw".
// Review the check: a read-only view of the confirmed check and the reviewer's Approve or Send back; the person who confirmed it sees the
// same page with Approve off and why. Sending, the press lock and the error words are the existing ledger writes (useLedgerWrites);
// "confirmed" and "approved" are said only from the re-read. Nothing is posted to QuickBooks from here.
import Link from 'next/link';
import { useContext, useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, FileUpload, formatDate, formatDayTime, PROOF_MAX_BYTES, Tag, TextArea, useIsPhone, useToast } from '@/components';
import { PROOF_ACCEPT, evidenceLabel, postedBy, type Readback, type State } from '@/features/ledger-source/labels';
import { useLedgerWrites } from '@/features/ledger-source/LedgerSourcePanel';
import { LedgerResolutionActions } from '@/features/ledger-source-resolution/LedgerResolutionActions';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { StationPickContext, useViewedStation } from '@/features/stations/viewing';
import { errorText, hubStart } from '@/features/finance/reports/service';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { usePersonName } from '../who';
import { naira } from '@/features/finance/naira';
import { accountsDiffer, BooksChanges } from './BooksChanges';
import { confirmHeld, decideHeld, finished, FOUND_CHOICES, FOUND_WORDS, NOT_RECORDED, onlyEvidence, OUTCOME_WORDS, PSL_TO_CONFIRM, stationOf, working, type Station } from './model';

import '@/features/stations/stations.css';
import './ledger-stations.css';

const chidi = (title: ReactNode, working = false) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} working={working} />
    {title}
  </span>
);
const known = (v: string | null | undefined) => (v && v.trim() !== '' ? v : NOT_RECORDED);
const suppliedBy = (r: Readback) => `${r.supplied.by} · ${formatDayTime(r.supplied.at)}`;
function amountWords(a: Readback['amount']): string {
  if (!a) return NOT_RECORDED;
  const naira_ = (a.currency ?? 'NGN') === 'NGN' ? naira(a.value, '') : '';
  return `${naira_ || `${a.currency ?? ''} ${a.value}`.trim()} · from QuickBooks`;
}
function basisWords(r: Readback): string {
  const b = r.observation_basis;
  if (!b) return NOT_RECORDED;
  if (b.kind === 'proof_file') return r.has_attachment ? 'A proof file the person attached' : 'A proof file (not available to you)';
  return `QuickBooks read${b.read_at ? ` · ${formatDayTime(b.read_at)}` : ''}${b.amount ? ` · ${amountWords({ value: b.amount, currency: b.currency, at: b.read_at ?? '' })}` : ''}`;
}
type MonthReading = NonNullable<Readback['month_reading']>;
const count = (n: number | null, what: string) => (n === null ? `${what} not recorded` : `${n} ${what}`);
const readWords = (m: MonthReading) => `Chidi read ${m.month} from QuickBooks on ${formatDayTime(m.checked_at)}: ${count(m.accounts, 'accounts')}, ${count(m.entries, 'entries')}, through ${formatDate(m.through)}.`;
const changedWords = (r: Readback) =>
  r.changed === null
    ? 'Nothing: this is the first capture'
    : r.changed.length === 0
      ? 'Nothing differs from the capture it replaces'
      : r.changed.map((c) => `${c.field}: was ${c.was}, now ${c.now}`).join(' · ');

export function LedgerStations(props: LineActionsProps<Readback>) {
  const { readback: r, ctx } = props;
  const viewed = useViewedStation();
  const station: Station = viewed === 'observe' || viewed === 'review' ? viewed : stationOf(r);
  const w = useLedgerWrites(props);
  const phone = useIsPhone();
  const [found, setFound] = useState<State | ''>('');
  const [file, setFile] = useState<File | null>(null);
  const [chosen, setChosen] = useState('');
  const [reason, setReason] = useState('');
  const evidence = chosen || onlyEvidence(r);
  const s = r.source;

  const references = useReference([
    {
      key: 'record',
      label: 'The supplied record',
      body: (
        <ul className="sl-receipt__lines">
          <li>{r.month_reading ? `Books · ${r.month_reading.company}, ${r.month_reading.month}` : `Reference · ${known(s.source_reference)}`}</li>
          <li>Supplied by · {suppliedBy(r)}</li>
          <li>Posted by · {postedBy(s.incumbent_user_reference)}</li>
          <li>Entity · {r.month_reading ? r.month_reading.company : known(s.entity)}</li>
          <li>Transaction date · {s.transaction_date ? formatDate(s.transaction_date) : NOT_RECORDED}</li>
          <li>Accounting period · {known(s.accounting_period)}</li>
        </ul>
      ),
    },
    ...(r.observation
      ? [
          {
            key: 'check',
            label: 'The check',
            body: (
              <ul className="sl-receipt__lines">
                <li>Found in QuickBooks · {FOUND_WORDS[r.observation.state]}</li>
                <li>Observed · {r.observation.observed_at ? formatDayTime(r.observation.observed_at) : NOT_RECORDED}</li>
                {r.has_attachment && r.check_id !== null && (
                  <li>
                    <a className="psl-link cmp-target" href={`/api/v1/work/${ctx.workId}/incumbent-reference/observations/${r.check_id}`}>
                      Proof attached
                    </a>
                  </li>
                )}
              </ul>
            ),
          },
        ]
      : []),
  ]);

  const problem = w.shown ? (
    <>
      {w.text}
      {w.detail && <> {w.detail}</>}
    </>
  ) : null;
  const duplicate = r.conflict_id !== null;
  // the older duplicate, re-check and restart controls stay reachable under the station
  const more = (duplicate || r.verified !== null || ctx.state === 'cancelled') && <LedgerResolutionActions {...props} bare />;
  // a month Chidi has not finished reading has nothing for a person to check at either station, and no single transaction's fields
  if (working(r) && r.month_reading && !r.check_again)
    return (
      <div className="wr-actions lg">
        <ReadingStation r={r} month={r.month_reading} phone={phone} cancelled={ctx.state === 'cancelled'} />
        {more}
      </div>
    );

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions lg">
        {station === 'observe' && r.check_again && <AgainStation {...props} again={r.check_again} phone={phone} references={references.links} />}
        {station === 'review' && r.check_again && <EarlierStation r={r} again={r.check_again} phone={phone} references={references.links} />}
        {station === 'observe' && !r.check_again && (
          <CheckStation r={r} w={w} found={found} setFound={setFound} file={file} setFile={setFile} phone={phone} references={references.links} problem={problem} duplicate={duplicate} />
        )}
        {station === 'review' && !r.check_again && (
          <ReviewStation r={r} w={w} evidence={evidence} setChosen={setChosen} reason={reason} setReason={setReason} phone={phone} references={references.links} problem={problem} />
        )}
        {more}
        {references.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Writes = ReturnType<typeof useLedgerWrites>;

const CANT_CONFIRM = 'Only the Finance Lead can confirm the books.';
const CANT_REVIEW = 'A second Finance person reviews; it can’t be the person who confirmed.';
/** 19 Dec 2026: the Finance Lead may review and approve a check she confirmed herself. */
const LEAD_SELF_REVIEW = 'You confirmed this. As Finance Lead you can also approve it.';

function CheckStation({ r, w, found, setFound, file, setFile, phone, references, problem, duplicate }: { r: Readback; w: Writes; found: State | ''; setFound: (s: State | '') => void; file: File | null; setFile: (f: File | null) => void; phone: boolean; references: ReactNode; problem: ReactNode; duplicate: boolean }) {
  const name = usePersonName();
  const s = r.source;
  const month = r.month_reading;
  const confirm = month ? w.confirmMonth : w.observe;
  const open = confirm !== undefined && r.can_observe;
  const wait = working(r);
  const seen = open ? found : (r.observation?.state ?? '');
  const held = confirmHeld(r, found, file);
  const lock = confirm ? (confirm.disabledReason ?? w.send.lockedReason(confirm.id) ?? (w.lockedAny ? 'Check the page before trying again.' : null)) : null;
  const incomplete = month && !month.complete ? `Chidi’s reading of ${month.month} isn’t complete, so it can’t be confirmed. Read the books again from the monthly reports page.` : null;
  const lines: ReceiptLine[] = month ? [
    { key: 'month', label: 'Books', value: `${month.company} · ${month.month}`, sub: 'Read by Chidi from QuickBooks' },
    { key: 'read', label: 'Chidi’s reading', value: month.complete ? 'Complete' : 'Not complete', sub: `Through ${formatDate(month.through)}` },
    { key: 'posted', label: 'Posted', value: 'Nothing is posted', sub: 'Never from here' },
  ] : [
    { key: 'ref', label: 'Reference', value: known(s.source_reference), sub: 'As supplied' },
    { key: 'seen', label: 'Found in QuickBooks', value: seen === '' ? 'Not chosen yet' : FOUND_WORDS[seen], sub: open ? 'What you saw' : 'What was seen' },
    { key: 'proof', label: 'Proof', value: r.has_attachment ? 'Attached' : !r.proof_required ? 'Not needed' : file ? file.name : 'Not attached yet', sub: !r.proof_required ? 'QuickBooks was read' : undefined },
    { key: 'posted', label: 'Posted', value: 'Nothing is posted', sub: 'Never from here' },
  ];
  const action = open && confirm && month ? { label: `Confirm ${month.month.split(' ')[0]}’s books`, reason: lock ?? incomplete, busy: w.starting || w.send.pending === confirm.id, busyLabel: 'Working…', disabled: !w.idle, onClick: () => void w.confirmReading() }
    : open && confirm ? { label: 'Confirm what I saw', reason: lock ?? held, busy: w.starting || w.send.pending === confirm.id, busyLabel: 'Working…', disabled: !w.idle, onClick: () => seen !== '' && void w.recordObservation(seen, r.proof_required ? file : null) } : !open && !wait && r.check_id === null && !duplicate ? { label: month ? `Confirm ${month.month.split(' ')[0]}’s books` : 'Confirm what I saw', reason: CANT_CONFIRM, onClick: () => undefined } : undefined;
  return (
    <StationLayout
      id="station-incumbent-reference"
      label="Check a transaction"
      title={chidi(wait ? 'Chidi is reading the reference' : phone ? <span><strong>Chidi’s check.</strong> Change anything</span> : 'Chidi’s check · change anything', wait)}
      badge={wait ? <Tag tone="agent" pulse>WORKING</Tag> : open ? <Tag tone="neutral">Draft</Tag> : r.observation !== null ? <Tag tone="done">Confirmed</Tag> : <Tag tone="waiting">WAITING</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            {wait
              ? 'Chidi is reading the supplied reference and will tell you when it is ready for your check. Nothing is recorded before that.'
              : month
                ? `${readWords(month)} Check it, then confirm the books.`
                : 'Chidi read the supplied reference and filled in everything it could. Chidi can’t see QuickBooks, so the last block is the one thing only you can enter. Check it, then confirm what you saw.'}
          </p>
          {month ? (
            <>
          <ColHead title="What Chidi read" note="From QuickBooks, read only" />
          <FieldRow label="Company" why="The company the QuickBooks connection reads. Nothing in QuickBooks is changed.">
            <RowText label="Company">{month.company}</RowText>
          </FieldRow>
          <FieldRow label="Month" why="The month Chidi read, as one reading of the books.">
            <RowText label="Month">{month.month}</RowText>
          </FieldRow>
          <FieldRow label="Read by Chidi" why="When Chidi read the month. Confirming does not read QuickBooks again.">
            <RowText label="Read by Chidi">{formatDayTime(month.checked_at)}</RowText>
          </FieldRow>
          <FieldRow label="Accounts" why="The accounts in the trial balance Chidi read.">
            <RowText label="Accounts">{month.accounts === null ? NOT_RECORDED : month.accounts}</RowText>
          </FieldRow>
          <FieldRow label="Entries" why="The journal entries Chidi read for the month.">
            <RowText label="Entries">{month.entries === null ? NOT_RECORDED : month.entries}</RowText>
          </FieldRow>
          <FieldRow label="Read through" why="The last day the reading covers.">
            <RowText label="Read through">{formatDate(month.through)}</RowText>
          </FieldRow>
          <FieldRow label="Complete?" why={month.complete ? 'QuickBooks gave every account and entry for the month.' : 'QuickBooks did not give every account or entry, so the reading stays uncertain. Chidi does not mark incomplete books as complete.'}>
            <RowText label="Complete?">{month.complete ? 'Complete' : 'Not complete'}</RowText>
          </FieldRow>
          <FieldRow label="Logged before?" why={duplicate ? 'Another capture uses this reference. The comparison is below the check.' : 'No other capture in this case uses this reference.'}>
            <RowText label="Logged before?">{duplicate ? 'Logged before' : 'Not logged before'}</RowText>
          </FieldRow>
          <FieldRow label="Reported as" why="Uncertain means QuickBooks did not give the whole month. Complete books are reported as posted. Chidi has not marked anything complete that QuickBooks did not give.">
            <RowText label="Reported as">{OUTCOME_WORDS[s.outcome] ?? NOT_RECORDED}</RowText>
          </FieldRow>
          {r.books_changes && <BooksChanges changes={r.books_changes} month={month.month} title={`What changed since the month approved on ${formatDate(r.books_changes.approved_at)}`} />}
            </>
          ) : (
            <>
          <ColHead title="The reference" note="From the supplied record" />
          <FieldRow label="Reference" why="The reference is kept exactly as it was supplied. Chidi has not changed the wording.">
            <RowText label="Reference">{known(s.source_reference)}</RowText>
          </FieldRow>
          <FieldRow label="Supplied by" why={`The person who added the supplied record, and when. Posted by: ${postedBy(s.incumbent_user_reference)}.`}>
            <RowText label="Supplied by">{suppliedBy(r)}</RowText>
          </FieldRow>
          <FieldRow label="Amount" why={r.amount ? 'The total a read of this record in QuickBooks kept. Chidi doesn’t estimate an amount.' : 'The supplied record has no amount and no QuickBooks read of this record has been kept, so none is shown. Chidi doesn’t estimate one.'}>
            <RowText label="Amount">{amountWords(r.amount)}</RowText>
          </FieldRow>
          <FieldRow label="Logged before?" why={duplicate ? 'Another capture uses this reference. The comparison is below the check.' : 'No other capture in this case uses this reference.'}>
            <RowText label="Logged before?">{duplicate ? 'Logged before' : 'Not logged before'}</RowText>
          </FieldRow>
          <FieldRow label="Date and period" why="Read from the supplied record.">
            <RowText label="Date and period">
              {s.transaction_date ? formatDate(s.transaction_date) : NOT_RECORDED} · {known(s.accounting_period)}
            </RowText>
          </FieldRow>
          <FieldRow label="What changed" why="A correction extends the capture it replaces. Each field that differs from that capture is listed.">
            <RowText label="What changed">{changedWords(r)}</RowText>
          </FieldRow>
          <FieldRow label="Reported as" why="What the supplied record says happened. Chidi has not checked it against QuickBooks.">
            <RowText label="Reported as">{OUTCOME_WORDS[s.outcome] ?? NOT_RECORDED}</RowText>
          </FieldRow>
          <ColHead title="What you saw in QuickBooks" note="Only you can look this up · Chidi can’t see QuickBooks" />
          <FieldRow label="Found in QuickBooks" why="Chidi can’t see QuickBooks, so it has not chosen an answer for you.">
            <ChoiceGroup label="Found in QuickBooks" choices={FOUND_CHOICES} value={seen === '' ? null : seen} onChange={(v) => setFound(v as State)} readOnly={!open} />
          </FieldRow>
          {open && r.proof_required && (
            <div className="lg-block">
              <p className="st-line" style={{ minHeight: 0 }}>QuickBooks couldn’t be read, so attach a screenshot or PDF of the record.</p>
              <FileUpload
                label="Proof of what you saw"
                accept={PROOF_ACCEPT}
                maxBytes={PROOF_MAX_BYTES}
                state={file ? { status: 'uploaded', name: file.name, size: file.size } : { status: 'empty' }}
                onFile={setFile}
                onRemove={() => setFile(null)}
              />
            </div>
          )}
            </>
          )}
          <FieldRow label="Account and treatment">
            <RowText label="Account and treatment">Finance’s choice. Chidi doesn’t suggest one and nothing here sets it.</RowText>
          </FieldRow>
          <p className="st-foot">{month ? 'Chidi read the books from QuickBooks. Confirming records that you checked the reading. Nothing is posted or changed in QuickBooks.' : 'Chidi read the supplied record. Only you can look the reference up in QuickBooks. Nothing is posted or changed there.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Check · updates as you change"
          lines={lines}
          card={phone}
          action={action}
          problem={problem}
          note={open ? `Records ${name} and the time. Nothing is posted or changed in QuickBooks. ${month ? 'Confirming the books' : 'Recording what you saw'} isn’t an approval.` : r.check_id !== null ? 'This check was confirmed. Nothing is posted or changed in QuickBooks.' : 'Nothing is posted or changed in QuickBooks.'}
          back={
            open && (found !== '' || file !== null) ? (
              <Button
                kind="text"
                onClick={() => {
                  setFound('');
                  setFile(null);
                }}
              >
                Back to Chidi’s draft
              </Button>
            ) : null
          }
          reference={references}
        >
          <p className="sl-label">Where the check goes next</p>
          <dl className="lg-next">
            <dt>Confirmed by</dt>
            <dd>{open ? 'You, when you press the button' : 'Recorded when the check was confirmed'}</dd>
            <dt>Reviewed by</dt>
            <dd>{r.viewer_finance_lead ? 'You, or another Finance person' : 'Must be someone else'}</dd>
          </dl>
          <div className="lg-confirm">
            <span className="lg-confirm__tag">{PSL_TO_CONFIRM} · 1</span>
            <p>Who may post in QuickBooks. Chidi never posts. Which roles can is not set yet.</p>
          </div>
        </Receipt>
      }
    />
  );
}

function ReviewStation({ r, w, evidence, setChosen, reason, setReason, phone, references, problem }: { r: Readback; w: Writes; evidence: string; setChosen: (v: string) => void; reason: string; setReason: (v: string) => void; phone: boolean; references: ReactNode; problem: ReactNode }) {
  const name = usePersonName();
  const o = r.observation;
  const month = r.month_reading;
  const d = r.latest_decision;
  // 20 Dec 2026 (P28): once the check is verified it is finished; the page stops offering a decision whatever else the read lists.
  const done = finished(r);
  const mine = !done && r.review_hold_code !== null;
  const canDecide = !done && w.review !== undefined && r.review_options.length > 0;
  const [others, setOthers] = useState(false);
  const suggested = r.review_evidence.find((e) => e.id === r.suggested_evidence_id);
  const listed = suggested && !others ? [suggested] : r.review_evidence;
  const own = canDecide && r.self_review;
  const lock = w.review ? (w.review.disabledReason ?? w.send.lockedReason(w.review.id) ?? (w.lockedAny ? 'Check the page before trying again.' : null)) : null;
  const decide = (verdict: 'approve' | 'reject') => ({
    label: verdict === 'approve' ? 'Approve' : 'Send back',
    kind: verdict === 'approve' ? ('primary' as const) : ('secondary' as const),
    reason: lock ?? decideHeld(r, verdict, evidence, reason),
    busy: w.send.pending === w.review?.id,
    busyLabel: 'Working…',
    disabled: !w.idle,
    onClick: () => void w.decide(verdict, Number(evidence), reason),
  });
  const off = { label: 'Approve', kind: 'primary' as const, reason: 'You confirmed this reference, so you can’t approve it.', onClick: () => undefined };
  const waiting = { label: 'Approve', kind: 'primary' as const, reason: CANT_REVIEW, onClick: () => undefined };
  const buttons = done ? [] : canDecide ? r.review_options.map(decide) : mine ? [off] : r.check_id !== null ? [waiting] : [];
  const lines: ReceiptLine[] = [
    { key: 'seen', label: month ? 'Chidi’s reading' : 'Seen in QuickBooks', value: o ? (month ? `${o.state === 'found' ? 'Confirmed' : FOUND_WORDS[o.state]} · ${month.month}` : FOUND_WORDS[o.state]) : NOT_RECORDED, sub: 'By the person who confirmed it' },
    ...(done && d ? [{ key: 'decision', label: 'Decision', value: d.verdict === 'approve' ? 'Approved' : 'Sent back', sub: `${d.reviewer} · ${formatDayTime(d.at)}` }] : []),
    { key: 'posted', label: 'Posted', value: 'Nothing is posted', sub: 'Never from here' },
  ];
  return (
    <StationLayout
      id="station-incumbent-reference"
      label="Review the check"
      title={chidi(phone ? <span><strong>What you are reviewing.</strong> Read only</span> : 'What you are reviewing · read only')}
      badge={done ? <Tag tone="done">APPROVED</Tag> : mine ? <Tag tone="waiting">NOT YOURS TO REVIEW</Tag> : canDecide ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="waiting">WAITING FOR THE REVIEWER</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Chidi checked the record for you. Reviewing is your decision, not Chidi’s. Chidi never approves.
          </p>
          <ColHead title="What you are reviewing" note="Read only" />
          <FieldRow label="Reference" why="The reference as it was supplied.">
            <RowText label="Reference">{month ? `${month.company} · ${month.month}` : known(r.source.source_reference)}</RowText>
          </FieldRow>
          <FieldRow label={month ? 'Chidi’s reading' : 'Seen in QuickBooks'} why={month ? 'Chidi read the books from QuickBooks. The person who confirmed the check recorded that the reading is right.' : 'Chidi can’t see QuickBooks. This is what the person who confirmed the check saw, so it is their observation, not Chidi’s.'}>
            <RowText label={month ? 'Chidi’s reading' : 'Seen in QuickBooks'}>
              {o ? `${month && o.state === 'found' ? 'Confirmed' : FOUND_WORDS[o.state]}${o.observed_at ? ` · ${formatDayTime(o.observed_at)}` : ''}` : NOT_RECORDED}
            </RowText>
          </FieldRow>
          <FieldRow label="Backed by" why="How the check was backed: QuickBooks' own figure from a read of this record, or the proof file the person attached.">
            <RowText label="Backed by">{basisWords(r)}</RowText>
          </FieldRow>
          {!done && (
            <FieldRow label="Independent" why={own ? 'The Finance Lead may also review a check she confirmed.' : 'The reviewer must be someone other than the person who confirmed the check.'}>
              <RowText label="Independent">{mine ? 'You confirmed it. You can’t review your own confirmation.' : own ? 'You confirmed it. As Finance Lead you can also approve it.' : 'You didn’t confirm it'}</RowText>
            </FieldRow>
          )}
          {d && (
            <FieldRow label="Decision" why="The latest decision on this check.">
              <RowText label="Decision">
                {d.reviewer} {d.verdict === 'approve' ? 'approved it' : 'sent it back'}
                {d.reason ? `: “${d.reason}”` : ''} · {formatDayTime(d.at)}
              </RowText>
            </FieldRow>
          )}
          <FieldRow label="Account and treatment">
            <RowText label="Account and treatment">Finance’s choice. Not part of this check.</RowText>
          </FieldRow>
          {month && r.books_changes && <BooksChanges changes={r.books_changes} month={month.month} title={`What changed since the month approved on ${formatDate(r.books_changes.approved_at)}`} />}
          {canDecide && r.review_evidence.length > 1 && (
            <FieldRow label="Reviewed against" why={suggested ? 'The owner decision behind who reviews ledger checks is picked for you. Choose another only if your decision rests on a different one.' : 'The evidence your decision rests on.'}>
              <ChoiceGroup label="Reviewed against" choices={listed.map((e) => ({ value: String(e.id), label: evidenceLabel(e) }))} value={evidence || null} onChange={setChosen} />
              {suggested && !others && (
                <Button kind="text" onClick={() => setOthers(true)}>
                  Choose another
                </Button>
              )}
            </FieldRow>
          )}
          {canDecide && (
            <div className="lg-block">
              <TextArea label="Reason, needed only if you send it back" limit={2000} value={reason} onChange={(ev) => setReason(ev.target.value)} />
            </div>
          )}
          {mine && <Callout kind="info">You can’t review a reference you confirmed. The ledger reviewer does. Approve is off for you.</Callout>}
          {own && <Callout kind="info">{LEAD_SELF_REVIEW}</Callout>}
          <p className="st-foot">{done ? 'This check is finished. The trial balance is next. Nothing is posted.' : 'You see what was confirmed. The decision is the reviewer’s. Nothing is posted.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Review · the confirmed check"
          lines={lines}
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          problem={problem}
          note={done ? 'This check is finished. The trial balance is next. Nothing is posted.' : own ? `${LEAD_SELF_REVIEW} Records ${name} and the time. Nothing is posted.` : canDecide ? `Records ${name} and the time. Send back returns it to the person who confirmed it, with your reason. Nothing is posted.` : mine ? 'Approve is off because you can’t review your own confirmation. Nothing is posted.' : 'Nothing is posted.'}
          reference={references}
        />
      }
    />
  );
}

/** Station 1 while Chidi reads a month: the month, what is known to have changed, and nothing to press. */
function ReadingStation({ r, month, phone, cancelled }: { r: Readback; month: MonthReading; phone: boolean; cancelled: boolean }) {
  const books = `the ${month.month} books${r.predecessor_id === null ? '' : ' again'}`;
  const stopped = cancelled || r.finding !== '';   // the server words a finding here only where nothing will run by itself
  return (
    <StationLayout
      id="station-incumbent-reference"
      label="Check a transaction"
      title={chidi(cancelled ? `This work was stopped before Chidi read ${books}` : stopped ? `Chidi has not read ${books} yet` : `Chidi is reading ${books}`, !stopped)}
      badge={cancelled ? <Tag tone="neutral">STOPPED</Tag> : stopped ? <Tag tone="waiting">WAITING</Tag> : <Tag tone="agent" pulse>CHIDI IS WORKING</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            {cancelled ? 'Nothing runs while it is stopped.' : stopped ? r.finding : 'Nothing is needed from you now. The month comes here to be checked when Chidi has finished.'}
          </p>
          {r.books_changes && <BooksChanges changes={r.books_changes} month={month.month} title={`What changed since the month approved on ${formatDate(r.books_changes.approved_at)}`} />}
        </>
      }
      receipt={
        <Receipt
          title="Chidi’s reading"
          lines={[
            { key: 'month', label: 'Books', value: `${month.company} · ${month.month}` },
            { key: 'posted', label: 'Posted', value: 'Nothing is posted', sub: 'Never from here' },
          ]}
          card={phone}
          note="Nothing is posted or changed in QuickBooks."
        />
      }
    />
  );
}

type Again = NonNullable<Readback['check_again']>;

function againWords(a: Again): string {
  if (!a.changed) return a.words;
  if (!a.approved || !a.approved_at || !a.new_read_at || a.count === null) return `QuickBooks’ figures for ${a.month} changed after Chidi read them for this check.${a.new_read_at ? ` Chidi read them again on ${formatDate(a.new_read_at)}.` : ''}`;
  return `${a.approved_by} approved this month on ${formatDate(a.approved_at)}, from the books as Chidi read them on ${formatDate(a.read_at)}. Chidi read them again on ${formatDate(a.new_read_at)} and ${accountsDiffer(a.count)}. The approved check is kept in the history.`;
}
/** The reviewer's own words when the check was sent back. */
const sentBack = (r: Readback) => {
  const d = r.latest_decision;
  return d?.verdict === 'reject' ? ` ${d.reviewer} sent it back${d.reason ? `: “${d.reason}”` : '.'}` : '';
};
const againLines = (a: Again): ReceiptLine[] => [
  { key: 'read', label: a.approved ? 'Approved reading' : 'Reading on this check', value: formatDate(a.read_at) },
  ...(a.new_read_at ? [{ key: 'new', label: 'Newer reading', value: formatDate(a.new_read_at) }] : []),
  ...(a.count === null ? [] : [{ key: 'count', label: 'Accounts that differ', value: String(a.count), ...(!a.changed && a.approved_at ? { sub: `From the month approved on ${formatDate(a.approved_at)}` } : {}) }]),
  { key: 'posted', label: 'Posted', value: 'Nothing is posted', sub: 'Never from here' },
];

/** Station 1 once the books have moved on: the old reading's rows and confirm button give way to what changed and one press. */
function AgainStation({ readback: r, ctx, reload, again, phone, references }: LineActionsProps<Readback> & { again: Again; phone: boolean; references: ReactNode }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  async function start() {
    setBusy(true);
    setProblem(null);
    try {
      await hubStart(ctx.caseId, r.month_reading!.period, 'ledger');
      toast.show(again.changed ? 'Checking the new figures. Chidi is reading them.' : 'Checking the newest reading. Chidi is reading it.');
      await reload();
    } catch (e) {
      setProblem(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const monthly = again.monthly_url && <Link className="psl-link cmp-target" href={again.monthly_url}>Open monthly reports</Link>;
  return (
    <StationLayout
      id="station-incumbent-reference"
      label="Check a transaction"
      title={chidi(again.heading)}
      badge={again.can_start ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="waiting">WAITING</Tag>}
      work={
        <>
          <div className="lg-again">
            <Callout kind="warning" announce={false}>
              {againWords(again)}
              {!again.changed && sentBack(r)}
              {again.approved && !r.viewer_finance_lead && ' The Finance Lead can see which accounts changed and checks the new figures.'}
              {monthly && <> {monthly}</>}
            </Callout>
          </div>
          {r.books_changes?.accounts && <BooksChanges changes={r.books_changes} month={again.month} title={again.changed ? 'What changed in QuickBooks' : `What changed since the month approved on ${formatDate(r.books_changes.approved_at)}`} />}
        </>
      }
      receipt={
        <Receipt
          title={again.changed ? 'New figures' : 'Check again'}
          lines={againLines(again)}
          card={phone}
          action={{ label: again.changed ? 'Check the new figures' : 'Check the newest reading', reason: again.can_start ? null : again.why, busy, busyLabel: 'Working…', onClick: () => void start() }}
          problem={problem}
          note="This starts the check again on the new reading. Nothing is changed in QuickBooks."
          reference={references}
        />
      }
    />
  );
}

/** Station 2 while the month waits to be checked again: the earlier decision as a record, and the way to station 1. */
function EarlierStation({ r, again, phone, references }: { r: Readback; again: Again; phone: boolean; references: ReactNode }) {
  const pick = useContext(StationPickContext);
  const words = again.approved && again.approved_at
    ? `Approved by ${again.approved_by} on ${formatDate(again.approved_at)}. QuickBooks’ figures changed since, so the month is checked again at station 1.`
    : `${again.heading}${again.changed ? ' after Chidi read them for this check' : ''}. The month is checked again at station 1.`;
  return (
    <StationLayout
      id="station-incumbent-reference"
      label="Review the check"
      title={chidi('The earlier check · read only')}
      badge={<Tag tone="waiting">CHECK AGAIN</Tag>}
      work={
        <div className="lg-again">
          <Callout kind="warning" announce={false}>
            {words}
            {!again.changed && sentBack(r)}
          </Callout>
          {pick && (
            <Button kind="text" onClick={() => pick('observe')}>
              Go to station 1
            </Button>
          )}
        </div>
      }
      receipt={<Receipt title="The earlier check" lines={againLines(again)} card={phone} note={r.latest_decision ? 'The earlier decision is kept in the history. Nothing is posted.' : 'Nothing is posted.'} reference={references} />}
    />
  );
}

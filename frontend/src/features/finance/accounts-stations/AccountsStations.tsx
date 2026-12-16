'use client';

// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's work page, one station on screen at a time, from the one accounting
// read. Line up: Chidi's working state, then the mapping (what lined up and what has no report line, shown "Not matched", never 0).
// Review: the Finance reviewer's take, decide and note (Approve, Send back, Reject as the read lists them). Publish: the factory's
// sending and receipt check, read only. Sending, the press lock and the error words are useWorkCommand's, and a result is told from the
// re-read. Nothing is posted to QuickBooks; the Adjustments, Notes, Balance sheet, Budget and Income breakdown stations are not drawn
// because this line holds no records for them yet.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, AgentChecklist, Callout, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import type { Readback } from '@/features/accounts-intake/accountingAdapter';
import { amountWord, statusWord } from '@/features/accounts-intake/model';
import { decideHeld, decideInputs, NOTE_MAX, PUBLISH_IDS, PUBLISH_TEXT, accountingBoard, jobRows } from '@/features/accounts-intake/publishModel';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { usePersonName } from '../who';
import { firstTask, lineupSteps, lining, matchOf, NOT_MATCHED, NOT_YET, partsOf, stationOf, VERDICT_WORDS, type Station } from './model';

import '@/features/stations/stations.css';
import './accounts-stations.css';

const chidi = (title: ReactNode, working = false) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} working={working} />
    {title}
  </span>
);
const NOT_POSTED = 'Not posted to QuickBooks';

export function AccountsStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const viewed = useViewedStation();
  const station: Station = viewed === 'lineup' || viewed === 'review' || viewed === 'verify' ? viewed : stationOf(r);
  const phone = useIsPhone();
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const [chosen, setChosen] = useState('');
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const problem = send.notice?.kind === 'error' ? send.notice.detail ?? send.notice.text : null;
  const references = useReference([
    { key: 'mapping', label: 'Approved mapping', body: <p>{r.mapping ? `${r.mapping.entity} · ${r.mapping.period} · ${r.mapping.currency}` : 'The mapping is not ready yet.'}</p> },
  ]);
  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions ac">
        {station === 'lineup' && <LineUp r={r} phone={phone} references={references.links} />}
        {station === 'review' && (
          <Review r={r} commands={commands} send={send} phone={phone} note={note} setNote={setNote} chosen={chosen} setChosen={setChosen} problem={problem} references={references.links} />
        )}
        {station === 'verify' && <Publish r={r} phone={phone} references={references.links} />}
        {references.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

function LineUp({ r, phone, references }: { r: Readback; phone: boolean; references: ReactNode }) {
  const w = r.work;
  const wait = lining(r);
  const rows = r.mapping?.rows ?? [];
  const m = matchOf(rows);
  const more = r.mapping?.has_more_rows === true;
  const lines: ReceiptLine[] = wait
    ? [
        { key: 'tb', label: 'Trial balance', value: w.source_id !== null ? 'Source accepted' : NOT_YET },
        { key: 'matched', label: 'Matched so far', value: NOT_YET, sub: 'By the approved mapping' },
        { key: 'gaps', label: 'Accounts with no report line', value: NOT_YET, sub: 'Not counted yet' },
      ]
    : [
        { key: 'rows', label: 'Accounts read', value: r.mapping ? `${m.total}${more ? ' or more' : ''}` : NOT_YET },
        { key: 'matched', label: 'Matched by the approved mapping', value: r.mapping ? String(m.matched) : NOT_YET },
        { key: 'gaps', label: 'No report line', value: r.mapping ? `${m.unmatched.length}, shown “${NOT_MATCHED.toLowerCase()}”` : NOT_YET, sub: 'Never shown as 0' },
      ];
  return (
    <StationLayout
      id="station-accounting"
      label="Line up"
      title={chidi(wait ? 'Chidi is lining up the accounts' : phone ? <span><strong>Chidi’s mapping.</strong> Read only</span> : 'Chidi’s mapping · read only', wait)}
      badge={wait ? <Tag tone="agent" pulse>CHIDI IS WORKING</Tag> : <Tag tone="done">Lined up</Tag>}
      work={
        wait ? (
          <div className="ac-agent">
            <AgentChecklist agent="chidi" task="Lining up the accounts" status="working" steps={lineupSteps(r)} foot="You can leave this page. Chidi tells you when the mapping is ready for review." />
          </div>
        ) : (
          <>
            <p className="st-line" style={{ minHeight: 0 }}>
              Chidi lined up the trial balance with the approved mapping. An account with no report line is shown “not matched”, never as 0. The Finance reviewer checks the mapping at the Review station.
            </p>
            {r.mappingFailed && <Callout kind="warning">We couldn’t load the mapped rows.</Callout>}
            <ColHead title="Matched by the approved mapping" note={r.mapping ? `${m.matched} of ${m.total}${more ? ' shown' : ''}` : undefined} />
            <FieldRow label="Matched" why="These accounts already have a report line in the approved mapping from Setup. Nothing is changed here.">
              <RowText label="Matched">{r.mapping ? `${m.matched} accounts` : NOT_YET}</RowText>
            </FieldRow>
            <ColHead title="Accounts with no report line" note={`${m.unmatched.length}`} />
            {m.unmatched.length === 0 && (
              <FieldRow label="None" bare>
                <RowText label="Accounts with no report line">Every account read has a report line.</RowText>
              </FieldRow>
            )}
            {m.unmatched.map((x, i) => (
              <FieldRow key={`${i}-${x.account}`} label={x.account} why="This account has no report line in the approved mapping. It stays “not matched” until the reviewer decides; Chidi does not put it anywhere.">
                <RowText label={`${x.account} balance`}>
                  <span className="ac-amount">{amountWord(x.amount)}</span> · {NOT_MATCHED}
                </RowText>
              </FieldRow>
            ))}
            <p className="st-foot">Chidi matched and flagged. Approving a mapping is the Finance reviewer’s decision, at the Review station.</p>
          </>
        )
      }
      receipt={
        <Receipt
          title={wait ? 'So far · updates as Chidi works' : 'Mapping · updates as it changes'}
          lines={lines}
          card={phone}
          note={wait ? 'When Chidi is done the reviewer checks the mapping. Nothing is recorded before that.' : NOT_POSTED + '. The approved mapping in Setup doesn’t change.'}
          reference={references}
        />
      }
    />
  );
}

function Review({ r, commands, send, phone, note, setNote, chosen, setChosen, problem, references }: { r: Readback; commands: LineActionsProps<Readback>['commands']; send: ReturnType<typeof useWorkCommand>; phone: boolean; note: string; setNote: (v: string) => void; chosen: string; setChosen: (v: string) => void; problem: ReactNode; references: ReactNode }) {
  const name = usePersonName();
  const w = r.work;
  const task = firstTask(r);
  const claim = task?.can_claim ? commands.find((c) => c.id === PUBLISH_IDS.claim(task.id)) : undefined;
  const decide = task?.can_decide ? commands.find((c) => c.id === PUBLISH_IDS.decide(task.id)) : undefined;
  const evidence = chosen || (w.review_evidence.length === 1 ? String(w.review_evidence[0].id) : '');
  const parts = partsOf(r);
  const lock = (c: { id: string; disabledReason?: string }) => c.disabledReason ?? send.lockedReason(c.id);
  const verdicts = (['approve', 'return', 'reject'] as const).filter((v) => task?.verdicts.includes(v));
  const press = async (verdict: (typeof verdicts)[number]) => {
    if (!decide || send.busy) return;
    if ((await send.run(decide, decideInputs(verdict, note, evidence))) === 'sent') setNote('');
  };
  const buttons = decide
    ? verdicts.map((v) => ({ label: VERDICT_WORDS[v], kind: v === 'approve' ? ('primary' as const) : ('secondary' as const), reason: lock(decide) ?? decideHeld(v, note, evidence), busy: send.pending === decide.id, busyLabel: 'Working…', disabled: send.busy, onClick: () => void press(v) }))
    : claim
      ? [{ label: claim.label, kind: 'primary' as const, reason: lock(claim), busy: send.pending === claim.id, busyLabel: 'Working…', disabled: send.busy, onClick: () => void send.run(claim) }]
      : [];
  const lines: ReceiptLine[] = [
    { key: 'parts', label: 'Parts reviewed', value: parts.total > 0 ? `${parts.approved} of ${parts.total}` : NOT_YET },
    { key: 'left', label: 'Reviews open', value: String(w.tasks.length), sub: 'Each part is approved on its own' },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'Never from here' },
  ];
  const mine = task !== null;
  return (
    <StationLayout
      id="station-accounting"
      label="Review"
      title={chidi(phone ? <span><strong>What you are reviewing.</strong> Read only</span> : 'What you are reviewing · source, mapping, adjustments')}
      badge={parts.total > 0 && parts.approved === parts.total ? <Tag tone="done">APPROVED</Tag> : mine ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="waiting">WAITING FOR THE REVIEWER</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Chidi summarised the source, the mapping and the adjustments. Reviewing is your decision, not Chidi’s. Chidi never approves.
          </p>
          <ColHead title="What you are reviewing" note={mine ? 'Read only, except your decision' : 'Read only'} />
          {w.review_stations.length === 0 && (
            <FieldRow label="Reviews" bare>
              <RowText label="Reviews">No review has been opened yet.</RowText>
            </FieldRow>
          )}
          {w.review_stations.map((s, si) =>
            s.subjects.map((sub, i) => (
              <FieldRow key={`${si}-${i}`} label={s.label} why="Each part of the accounts is reviewed on its own. Approving a part doesn’t publish anything.">
                <RowText label={s.label}>
                  {statusWord(sub.status)}
                  {sub.reviewed_at ? ` · ${formatDayTime(sub.reviewed_at)}` : ''}
                </RowText>
              </FieldRow>
            )),
          )}
          {decide && w.review_evidence.length > 1 && (
            <FieldRow label="Reviewed against" why="The evidence your decision rests on.">
              <ChoiceGroup label="Reviewed against" choices={w.review_evidence.map((e) => ({ value: String(e.id), label: `Evidence ${e.id} · version ${e.version}` }))} value={evidence || null} onChange={setChosen} />
            </FieldRow>
          )}
          {decide && w.review_evidence.length === 0 && <Callout kind="warning">{PUBLISH_TEXT.noEvidence}</Callout>}
          {decide && (
            <div className="ac-block">
              <TextArea label={verdicts.some((v) => v !== 'approve') ? 'Reason, needed only if you send it back' : 'Note'} limit={NOTE_MAX} value={note} onChange={(ev) => setNote(ev.target.value)} />
            </div>
          )}
          <p className="st-foot">You see what the line holds. Chidi never approves.</p>
        </>
      }
      receipt={
        <Receipt
          title="Review · the accounts"
          lines={lines}
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          problem={problem}
          note={decide ? `Records ${name} and the time. Send back returns it with your note. Nothing is posted to QuickBooks.` : 'Nothing is posted to QuickBooks.'}
          reference={references}
        />
      }
    />
  );
}

function Publish({ r, phone, references }: { r: Readback; phone: boolean; references: ReactNode }) {
  const w = r.work;
  const p = w.publication;
  const jobs = jobRows(w);
  const board = accountingBoard(w);
  const uncertain = board === 'uncertain';
  const got = p?.receipt_ids.length ?? null;
  const lines: ReceiptLine[] = [
    { key: 'sent', label: 'Sent to', value: jobs.length > 0 ? `${jobs.length} ${jobs.length === 1 ? 'delivery' : 'deliveries'}` : NOT_YET },
    { key: 'receipts', label: 'Receipts', value: got === null ? NOT_YET : String(got), sub: 'Checked by the factory' },
    { key: 'verified', label: 'Verified', value: p ? formatDayTime(p.verified_at) : NOT_YET },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'This report is not posted' },
  ];
  const steps = [
    [w.mapping_id, 'Mapped accounts'],
    [w.allocation_id, 'Allocated to business units'],
    [w.formula_id, 'Applied the formula rule'],
    [w.report_version_id, 'Report drafted'],
  ] as const;
  return (
    <StationLayout
      id="station-accounting"
      label="Publish"
      title={chidi(phone ? <span><strong>What goes out.</strong> The accounts</span> : 'What goes out · the accounts')}
      badge={board === 'verified' ? <Tag tone="done">PUBLISHED · RECEIPTS CHECKED</Tag> : uncertain ? <Tag tone="person">CHECK THE DELIVERY</Tag> : <Tag tone="agent">THE FACTORY IS WORKING</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            {p
              ? `The factory published the accounts on ${formatDayTime(p.published_at)} and checks each receipt. It doesn’t resend on its own: a missing receipt is checked first.`
              : 'After every review is approved the factory drafts the report, sends the PDF and checks that each person received it. Nothing goes out before then.'}
          </p>
          {uncertain && <Callout kind="warning">We don’t know if the accounts reached everyone. No new delivery is allowed until this is checked, so nobody gets it twice. {w.can_reconcile ? 'Use Check what happened at the top of the page.' : ''}</Callout>}
          <ColHead title="The report" note={w.calculated_at ? `Calculated ${formatDayTime(w.calculated_at)}` : 'Not calculated yet'} />
          {steps.map(([id, label]) => (
            <FieldRow key={label} label={label}>
              <RowText label={label}>{id !== null ? 'Done' : 'Not yet'}</RowText>
            </FieldRow>
          ))}
          {jobs.length > 0 && <ColHead title="Delivery" note={got === null ? undefined : `${got} receipts`} />}
          {jobs.map((j) => (
            <FieldRow key={j.id} label={j.label} why="The status of this delivery as the factory last read it.">
              <RowText label={j.label}>{j.status}</RowText>
            </FieldRow>
          ))}
          <FieldRow label="Posted to QuickBooks">
            <RowText label="Posted to QuickBooks">Never. This report is not posted.</RowText>
          </FieldRow>
          <p className="st-foot">The factory checks receipts. A missing one is investigated before anything is sent again.</p>
        </>
      }
      receipt={<Receipt title="Publication · the accounts" lines={lines} card={phone} note="Nothing is posted to QuickBooks." reference={references} />}
    />
  );
}

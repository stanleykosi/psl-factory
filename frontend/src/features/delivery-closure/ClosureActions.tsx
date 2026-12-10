'use client';

// F-118: the closure page's own controls (the adapter's `Actions` slot): close or return, replace the report, confirm milestone
// notifications. 10 Dec 2026 (L18 boards): Project closure is four stations, one on screen at a time: Closure report, Finance confirms,
// Closure decision, and Closed. Which station is on screen comes from useViewedStation(), falling back to the live state.
// Sending, locking and error words stay useWorkCommand's; "Closed" and "returned" are told only from the re-read.
import Link from 'next/link';
import { useState } from 'react';

import { Callout, Select, Tag, TextArea, useIsPhone } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { closureNotice, closureSections, decideHeld, decisionTask, IDS, NOTE_LIMIT, proofLabel, stateOf, TEXT, type Readback } from './closureModel';
import { FinanceForm, ReplaceForm } from './ClosureForms';
import { Press } from './Press';

import '@/features/stations/stations.css';
import './closure.css';

type Station = 'report' | 'finance' | 'decision' | 'closed';
const STATIONS: Station[] = ['report', 'finance', 'decision', 'closed'];
const PSL_TO_CONFIRM = 'PSL to confirm';

function stationOf(rb: Readback, hasDecide: boolean, hasReplace: boolean, hasFinance: boolean): Station {
  if (rb.checklist.recorded_closure_id !== null) return 'closed';
  if (hasDecide) return 'decision';
  if (hasReplace) return 'report';
  if (hasFinance) return 'finance';
  if (rb.checklist.ready_to_prepare || rb.checklist.review) return 'decision';
  return 'report';
}

export function ClosureActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const [note, setNote] = useState('');
  const [proof, setProof] = useState<string | undefined>(undefined);
  const [lastId, setLastId] = useState<string | null>(null);
  const decide = commands.find((c) => c.id === IDS.decide);
  const replace = commands.find((c) => c.id === IDS.replace);
  const finance = commands.find((c) => c.id === IDS.finance);
  const proofs = readback.decision?.proofs ?? [];
  const offered = decisionTask(readback.work, readback.decision)?.verdicts ?? [];
  const notice = send.notice?.kind === 'error' ? closureNotice(send.notice, lastId) : null;
  const changed = notice?.text === TEXT.stale;
  const retro = readback.checklist.checks.find((c) => c.key === 'retrospective');
  const closureState = stateOf(readback);

  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(readback, Boolean(decide), Boolean(replace), Boolean(finance));

  const verdict = async (v: 'approve' | 'return') => {
    if (!decide || decideHeld(v, note, proof, proofs) !== null) return;
    setLastId(IDS.decide);
    // the note goes as typed; it is kept when the press is refused, and cleared only when the write was accepted
    if ((await send.run(decide, { verdict: v, note, ...(proof ? { evidence_id: Number(proof) } : {}) })) === 'sent') {
      setNote('');
      setProof(undefined);
    }
  };
  const submit = (id: string): typeof send.run => async (command, inputs) => {
    setLastId(id);
    return send.run(command, inputs);
  };
  const tracked = (id: string): typeof send => ({ ...send, run: submit(id) });

  const showInlineFinance = station === 'decision' && viewed === null && Boolean(finance);
  const allSections = closureSections(readback, ctx);
  const byKey = new Map(allSections.map((s) => [s.key, s]));
  const visibleKeys =
    station === 'report'
      ? new Set(['state', 'checks'])
      : station === 'finance'
        ? new Set(['state', 'finance'])
        : station === 'decision'
          ? new Set(['state', 'checks', ...(showInlineFinance ? ['finance'] : [])])
          : new Set(['state', 'debt']);
  const refSections = allSections.filter((s) => !visibleKeys.has(s.key));
  const reference = useReference(
    refSections.length > 0
      ? [
          {
            key: 'records',
            label: 'Closure records',
            body: (
              <>
                {refSections.map((section) => (
                  <SectionView key={section.key} section={section} level={3} />
                ))}
              </>
            ),
          },
        ]
      : [],
  );

  const checks = readback.checklist.checks;
  const doneChecks = checks.filter((c) => c.status === 'current' || c.status === 'recorded' || c.status === 'closed').length;
  const financeCheck = checks.find((c) => c.key === 'finance');
  const openInvoices = readback.checklist.debt?.items.length ?? null;

  const linksBar = ((retro?.status === 'held' || retro?.status === 'unknown') || readback.checklist.review) && (
    <div className="cl-links">
      {(retro?.status === 'held' || retro?.status === 'unknown') && (
        <Link href={`/projects/${readback.caseId}/retrospective?dossier=${readback.dossierId}`}>Write the retrospective</Link>
      )}
      {readback.checklist.review && (
        <Link href={`/projects/${readback.caseId}/documents/${readback.checklist.review.version_id}`}>Review the closure report</Link>
      )}
    </div>
  );

  const reportLines: ReceiptLine[] = [
    { key: 'checks', label: 'Checks ready', value: `${doneChecks} of ${checks.length}` },
    { key: 'finance', label: 'Finance check', value: financeCheck?.status === 'current' || financeCheck?.status === 'recorded' ? 'Confirmed' : 'Pending' },
    { key: 'next', label: 'Next step', value: closureState === 'returned' ? 'Replace the report' : 'Finance confirms' },
  ];

  const financeLines: ReceiptLine[] = [
    { key: 'milestones', label: 'Milestone notifications', value: readback.finance ? readback.finance.milestones.length : 'Not available' },
    { key: 'status', label: 'Status', value: readback.finance?.confirmation_id !== null && readback.finance?.confirmation_id !== undefined ? 'Confirmed' : 'Pending' },
    { key: 'next', label: 'Next step', value: 'Closure decision' },
  ];

  const decisionLines: ReceiptLine[] = [
    { key: 'checks', label: 'Checks ready', value: `${doneChecks} of ${checks.length}` },
    { key: 'debt', label: 'Open receivables', value: openInvoices === null ? 'Finance view only' : openInvoices === 0 ? 'None open' : `${openInvoices} open` },
    { key: 'next', label: 'Next step', value: decide ? 'Your decision is needed' : closureState === 'closed' ? 'Closed' : 'Waiting' },
  ];

  const closedLines: ReceiptLine[] = [
    { key: 'closed', label: 'Closure record', value: readback.checklist.recorded_closure_id !== null ? `#${readback.checklist.recorded_closure_id}` : 'Not closed yet' },
    { key: 'checks', label: 'Checks satisfied', value: `${doneChecks} of ${checks.length}` },
    { key: 'debt', label: 'Still open with Finance', value: openInvoices === null ? 'Finance view only' : openInvoices === 0 ? 'None' : `${openInvoices} open` },
  ];

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {!decide && changed && note.trim() !== '' && <TextArea label="Your unsent note" readOnly value={note} onChange={() => undefined} />}
        {notice && (
          <Callout kind="problem">
            {notice.text}
            {notice.detail && <> {notice.detail}</>}
          </Callout>
        )}

        {station === 'report' && (
          <StationLayout
            id="station-report"
            label="Closure report"
            title={phone ? <span><strong>Closure report.</strong> {replace ? 'Replace the report' : 'Read only'}</span> : `Closure report · ${replace ? 'replace the report' : 'read only'}`}
            badge={closureState === 'returned' ? <Tag tone="person">RETURNED</Tag> : closureState === 'closed' ? <Tag tone="done">CLOSED</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {linksBar}
                {byKey.get('checks') && <SectionView section={byKey.get('checks')!} level={2} />}
                {replace && <ReplaceForm send={tracked(IDS.replace)} command={replace} />}
                <p className="st-foot">Closing the project never erases open debt; Finance keeps unpaid receivables open separately.</p>
              </>
            }
            receipt={
              <Receipt
                title="Closure report · updates as you change"
                lines={reportLines}
                card={phone}
                note="Finance confirms milestone notifications before the PMO Lead makes the closure decision."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'finance' && (
          <StationLayout
            id="station-finance"
            label="Finance check"
            title={phone ? <span><strong>Finance check.</strong> Milestone notifications</span> : 'Money in the closure report · check against your records'}
            badge={finance ? <Tag tone="person">YOUR TURN</Tag> : financeCheck?.status === 'current' || financeCheck?.status === 'recorded' ? <Tag tone="done">CONFIRMED</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {linksBar}
                {byKey.get('finance') && <SectionView section={byKey.get('finance')!} level={2} />}
                {!byKey.get('finance') && !finance && (
                  <>
                    <ColHead title="Finance records" note={financeCheck?.status === 'current' || financeCheck?.status === 'recorded' ? 'Confirmed' : 'Pending'} />
                    <FieldRow label="Finance coverage">
                      <RowText label="Finance coverage">{financeCheck?.summary ?? PSL_TO_CONFIRM}</RowText>
                    </FieldRow>
                  </>
                )}
                {finance && <FinanceForm readback={readback} send={tracked(IDS.finance)} command={finance} />}
                <p className="st-foot">Unpaid invoices stay outstanding with Finance and are never shown as zero.</p>
              </>
            }
            receipt={
              <Receipt
                title="Finance · your turn"
                lines={financeLines}
                card={phone}
                note="Once Finance confirms milestone notifications, the closure decision opens for the PMO Lead."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'decision' && (
          <StationLayout
            id="station-decision"
            label="Closure decision"
            title={phone ? <span><strong>Closure decision.</strong> Read only</span> : 'Everything the decision rests on · read only'}
            badge={decide ? <Tag tone="person">YOUR TURN</Tag> : closureState === 'closed' ? <Tag tone="done">CLOSED</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {linksBar}
                {byKey.get('checks') && <SectionView section={byKey.get('checks')!} level={2} />}
                {showInlineFinance && byKey.get('finance') && <SectionView section={byKey.get('finance')!} level={2} />}
                {decide && (
                  <section className="wr-block" aria-label="Close or return">
                    <h3 className="wr-head">Close or return</h3>
                    <p className="wr-line">Closing the project doesn’t erase debt.</p>
                    {proofs.length === 0 ? (
                      <p className="wr-line">Your note will be recorded as closure decision proof.</p>
                    ) : (
                      <Select label="Proof to cite" optional placeholder="Choose a proof record" options={proofs.map((p) => ({ value: String(p.id), label: proofLabel(p) }))} value={proof} onChange={setProof} />
                    )}
                    <TextArea label="Note (needed to close or return)" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
                    <div className="wr-buttons">
                      {offered.includes('approve') && <Press send={send} command={decide} label="Close the project" held={decideHeld('approve', note, proof, proofs)} onPress={() => void verdict('approve')} />}
                      {offered.includes('return') && <Press send={send} command={decide} label="Return with a note" kind="secondary" held={decideHeld('return', note, proof, proofs)} onPress={() => void verdict('return')} />}
                    </div>
                  </section>
                )}
                {showInlineFinance && finance && <FinanceForm readback={readback} send={tracked(IDS.finance)} command={finance} />}
                <p className="st-foot">Closing ends project work; Finance keeps any open receivables on its own books.</p>
              </>
            }
            receipt={
              <Receipt
                title="Decision · PMO Lead"
                lines={decisionLines}
                card={phone}
                note="Closing the project records the PMO Lead and time. Return sends the report back with your note."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'closed' && (
          <StationLayout
            id="station-closed"
            label="Closed"
            title={phone ? <span><strong>Closure record.</strong> Read only</span> : 'Closure record · read only'}
            badge={readback.checklist.recorded_closure_id !== null ? <Tag tone="done">CLOSED</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {byKey.get('debt') && <SectionView section={byKey.get('debt')!} level={2} />}
                {readback.checklist.recorded_closure_id !== null && !byKey.get('debt') && (
                  <>
                    <ColHead title="Closure receipts" note="Recorded" />
                    <FieldRow label="Closure record">
                      <RowText label="Closure record">Recorded (#{readback.checklist.recorded_closure_id})</RowText>
                    </FieldRow>
                  </>
                )}
                <p className="st-foot">The closure record is final. Finance keeps any unpaid stage open until paid.</p>
              </>
            }
            receipt={
              <Receipt
                title="Closed · nothing more to do"
                lines={closedLines}
                card={phone}
                note="Full checklist and history sit behind Reference."
                reference={reference.links}
              />
            }
          />
        )}

        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

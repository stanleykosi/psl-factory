'use client';

// F-107: the BU totals page's own controls (the adapter's `Actions` slot): approve, return or withdraw a review on a source, rule or
// result the read lists. Which decisions are offered is the read's `review_subjects[]` and nothing else; the page infers no role. The
// evidence is chosen from `proofs[]`, never preselected. One press sends one request; "Recorded: Approved" is said only once the re-read
// no longer lists that purpose. F-107B adds Publish totals (Finance) and Confirm I received it (a recipient): each is one press and one request,
// never resent, and is said done only from the re-read (publication_id or receipt_id appears). The exception-rule form is not drawn here.
import { useState } from 'react';

import { Button, Callout, RadioGroup } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { needWords } from '@/features/finance/payroll/model';

import { decidable, decisionHeld, IDS, PURPOSE_WORDS, receiptOf, reviewNotice, TEXT, VERDICT_WORDS, viewOf, type Purpose, type Readback, type Verdict } from './model';

type Recorded = { purpose: Purpose; verdict: Verdict };

export function BusinessUnitActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [evidence, setEvidence] = useState<string | undefined>(undefined);
  const [recorded, setRecorded] = useState<Recorded[]>([]);
  // a press was accepted but the re-read does not show it yet: the control stays gone and the line says so
  const [sentPublish, setSentPublish] = useState(false);
  const [sentReceipt, setSentReceipt] = useState(false);
  if (readback.unavailable) return null;
  const bu = readback.bu;
  const view = viewOf(bu);
  const review = commands.find((c) => c.id === IDS.review);
  const purposes = decidable(bu, view);
  const listed = new Set(purposes);
  const notes = recorded;
  const notice = send.notice ? reviewNotice(send.notice) : null;
  const publish = commands.find((c) => c.id === IDS.publish);
  const receipt = commands.find((c) => c.id === IDS.receipt);
  const canPublish = view === 'publish';
  const canConfirm = view === 'reduced' && receiptOf(bu) === 'receipt';
  if (purposes.length === 0 && notes.length === 0 && !notice && !canPublish && !canConfirm) return null;

  const held = decisionHeld(bu, evidence);
  const reason = review?.disabledReason ?? send.lockedReason(IDS.review) ?? held;
  const reasonId = 'bu-decide-reason';
  const press = async (purpose: Purpose, verdict: Verdict) => {
    if (!review || reason !== null || evidence === undefined) return;
    const outcome = await send.run(review, { purpose, verdict, evidence_id: Number(evidence) });
    if (outcome === 'sent') {
      setRecorded((rows) => [...rows.filter((r) => r.purpose !== purpose), { purpose, verdict }]);
      setEvidence(undefined);
    }
  };
  const publishReason = publish?.disabledReason ?? send.lockedReason(IDS.publish);
  const receiptReason = receipt?.disabledReason ?? send.lockedReason(IDS.receipt);
  const pressPublish = async () => {
    if (!publish || publishReason !== null) return;
    if ((await send.run(publish)) === 'sent') setSentPublish(true);
  };
  const pressReceipt = async () => {
    if (!receipt || receiptReason !== null) return;
    if ((await send.run(receipt)) === 'sent') setSentReceipt(true);
  };
  const verdicts: Verdict[] = view === 'result' ? ['approve', 'return', 'revoke'] : ['approve', 'return'];
  const label = (v: Verdict) => (v === 'approve' ? 'Approve' : v === 'return' ? 'Return' : 'Withdraw approval');

  return (
    <div className="wr-actions">
      {purposes.length > 0 && (
        <section className="wr-block" aria-label="Decide">
          <h3 className="wr-head">{view === 'result' ? 'Decide · business unit reviewer' : 'Decide'}</h3>
          {view === 'source' && (
            <p className="wr-line">
              {bu.inputs?.mode === 'event' ? 'Approve this event source.' : 'Approve the payroll staff match as this run’s source.'} You see counts only, never individual pay.
            </p>
          )}
          {view === 'result' && listed.has('historical') && <p className="wr-line">A historical review is added if this replaces a period already published.</p>}
          {bu.proofs.length > 0 && (
            <RadioGroup
              legend="Evidence"
              value={evidence}
              onChange={setEvidence}
              disabled={send.busy}
              options={bu.proofs.map((p) => ({ value: String(p.id), label: `${needWords(p.kind)} · version ${p.version}` }))}
            />
          )}
          {reason !== null && (
            <p className="wr-line" id={reasonId}>
              {reason}
            </p>
          )}
          {purposes.map((purpose, at) => (
            <div key={purpose} className="wr-block" role="group" aria-label={PURPOSE_WORDS[purpose]}>
              <p className="wr-line">{PURPOSE_WORDS[purpose]}</p>
              <div className="wr-buttons">
                {verdicts.map((v) => (
                  <Button key={v} kind={v === 'approve' && at === 0 ? 'primary' : v === 'revoke' ? 'reject' : 'secondary'} disabled={send.busy || reason !== null} aria-describedby={reason !== null ? reasonId : undefined} busy={send.pending === IDS.review} busyLabel="Working…" onClick={() => void press(purpose, v)}>
                    {label(v)}
                  </Button>
                ))}
              </div>
            </div>
          ))}
        </section>
      )}
      {canPublish && (
        <section className="wr-block" aria-label="Publish">
          {sentPublish ? (
            <p className="wr-line">{TEXT.publishPending}</p>
          ) : (
            <>
              {publishReason !== null && (
                <p className="wr-line" id="bu-publish-reason">
                  {publishReason}
                </p>
              )}
              <div className="wr-buttons">
                <Button kind="primary" disabled={send.busy || publishReason !== null} aria-describedby={publishReason !== null ? 'bu-publish-reason' : undefined} busy={send.pending === IDS.publish} busyLabel="Working…" onClick={() => void pressPublish()}>
                  Publish totals
                </Button>
              </div>
            </>
          )}
        </section>
      )}
      {canConfirm && (
        <section className="wr-block" aria-label="Confirm receipt">
          {sentReceipt ? (
            <p className="wr-line">{TEXT.receiptPending}</p>
          ) : (
            <>
              <div className="wr-buttons">
                <Button kind="primary" disabled={send.busy || receiptReason !== null} aria-describedby={receiptReason !== null ? 'bu-receipt-reason' : undefined} busy={send.pending === IDS.receipt} busyLabel="Working…" onClick={() => void pressReceipt()}>
                  Confirm I received it
                </Button>
              </div>
              <p className="wr-line">{TEXT.receiptNote}</p>
              {receiptReason !== null && (
                <p className="wr-line" id="bu-receipt-reason">
                  {receiptReason}
                </p>
              )}
            </>
          )}
        </section>
      )}
      {notes.map((r) => (
        <p key={r.purpose} className="wr-line">
          {listed.has(r.purpose) ? TEXT.pending : `Recorded: ${VERDICT_WORDS[r.verdict]}`}
        </p>
      ))}
      {notice && (
        <Callout kind="problem">
          {notice.text}
          {notice.detail && <> {notice.detail}</>}
        </Callout>
      )}
    </div>
  );
}

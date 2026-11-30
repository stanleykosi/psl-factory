'use client';

// F-107: the BU totals page's own controls (the adapter's `Actions` slot): approve, return or withdraw a review on a source, rule or
// result the read lists. Which decisions are offered is the read's `review_subjects[]` and nothing else; the page infers no role. The
// evidence is chosen from `proofs[]`, never preselected. One press sends one request; "Recorded: Approved" is said only once the re-read
// no longer lists that purpose. Publishing, receipts and the exception-rule form are not drawn here (F-107B).
import { useState } from 'react';

import { Button, Callout, RadioGroup } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { decidable, decisionHeld, IDS, PURPOSE_WORDS, reviewNotice, TEXT, VERDICT_WORDS, viewOf, type Purpose, type Readback, type Verdict } from './model';

type Recorded = { purpose: Purpose; verdict: Verdict };

export function BusinessUnitActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [evidence, setEvidence] = useState<string | undefined>(undefined);
  const [recorded, setRecorded] = useState<Recorded[]>([]);
  if (readback.unavailable) return null;
  const bu = readback.bu;
  const view = viewOf(bu);
  const review = commands.find((c) => c.id === IDS.review);
  const purposes = decidable(bu, view);
  const listed = new Set(purposes);
  const notes = recorded;
  const notice = send.notice ? reviewNotice(send.notice) : null;
  if (purposes.length === 0 && notes.length === 0 && !notice) return null;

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
  const verdicts: Verdict[] = view === 'result' ? ['approve', 'return', 'revoke'] : ['approve', 'return'];
  const label = (v: Verdict) => (v === 'approve' ? 'Approve' : v === 'return' ? 'Return' : 'Withdraw approval');

  return (
    <div className="wr-actions">
      {purposes.length > 0 && (
        <section className="wr-block" aria-label="Decide">
          <h3 className="wr-head">{view === 'result' ? 'Decide · BU reviewer' : 'Decide'}</h3>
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
              options={bu.proofs.map((p) => ({ value: String(p.id), label: `${p.kind.replace(/_/g, ' ')} · version ${p.version}` }))}
            />
          )}
          {reason !== null && (
            <p className="wr-line" id={reasonId}>
              {reason}
            </p>
          )}
          {purposes.map((purpose) => (
            <div key={purpose} className="wr-block" role="group" aria-label={PURPOSE_WORDS[purpose]}>
              <p className="wr-line">{PURPOSE_WORDS[purpose]}</p>
              <div className="wr-buttons">
                {verdicts.map((v) => (
                  <Button key={v} kind={v === 'approve' ? 'primary' : 'secondary'} disabled={send.busy || reason !== null} aria-describedby={reason !== null ? reasonId : undefined} busy={send.pending === IDS.review} busyLabel="Working…" onClick={() => void press(purpose, v)}>
                    {label(v)}
                  </Button>
                ))}
              </div>
            </div>
          ))}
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

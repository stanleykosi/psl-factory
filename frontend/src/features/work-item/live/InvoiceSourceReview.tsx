'use client';

import { useEffect, useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import { Button, Callout, TextArea } from '@/components';

async function readReview(id: number) {
  return call(liveApi.GET('/api/v1/work/{work_id}/invoice-source-review', {
    params: { path: { work_id: id } },
  }));
}

export function InvoiceSourceReview({ id, paused, reload }: { id: number; paused?: boolean; reload: () => Promise<unknown> }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof readReview>>>();
  const review = data?.review;
  const retry = data?.coordinator_retry;
  const [reason, setReason] = useState('');
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    readReview(id).then(
      value => { if (active) setData(value); },
      () => { if (active) setMessage('Could not verify the source notes. Check again before continuing.'); },
    );
    return () => { active = false; };
  }, [id, attempt]);

  async function resolve() {
    if ((!review && !retry) || pending || !reason.trim()) return;
    setPending(true);
    try {
      if (review) {
        await call(liveApi.POST('/api/v1/work/{work_id}/invoice-source-review', {
          params: { path: { work_id: id }, ...csrfHeader },
          body: { packet_id: review.packet_id, digest: review.digest, reason: reason.trim() },
        }));
        setMessage('Check recorded. Invoice preparation will resume.');
      } else if (retry) {
        await call(liveApi.POST('/api/v1/work/{work_id}/coordination/{check_id}/retry', {
          params: { path: { work_id: id, check_id: retry.check_id }, ...csrfHeader },
          body: { revision: retry.revision, reason: reason.trim() },
        }));
        setMessage('A fresh check has been requested. The invoice still needs approval before it can be issued.');
      }
    } catch {
      setMessage('The check could not be confirmed. Reopen the latest notes before trying again.');
    } finally {
      setData(undefined);
      setReason('');
      setPending(false);
    }
    await reload();
  }

  if (retry && !review) return (
    <section className="work-next" aria-label="Invoice check paused">
      <h2>Invoice check paused</h2>
      <p>{retry.reason}</p>
      {retry.uncertain && <Callout kind="warning">The first request may have gone through. Check its history before requesting another paid check.</Callout>}
      <p>You can request one more check of the same billing records. This does not approve, issue or send the invoice.</p>
      <TextArea label="What did you check and why is a fresh check needed?" value={reason}
        disabled={pending} maxLength={2000} limit={2000} onChange={e => setReason(e.target.value)} />
      <Button kind="start" disabled={pending || !reason.trim()} onClick={() => void resolve()}>
        {pending ? 'Requesting…' : 'Request a fresh check'}
      </Button>
    </section>
  );
  const pausedText = paused ? 'The invoice check is paused. Ask the work owner to review the billing records and check history.'
    : 'Waiting for the assigned reviewer or Finance Lead to check the invoice sources.';
  if (!review) return (
    <Callout kind="warning" className="work-next">
      {message || (review === null ? pausedText : 'Checking invoice sources…')}
      {(message || review === null) && <Button onClick={() => {
        setMessage('');
        setAttempt(n => n + 1);
        void reload();
      }}>Check again</Button>}
    </Callout>
  );
  return (
    <section className="work-next" aria-label="Invoice source check">
      <h2>Check the invoice sources</h2>
      <p>Compare these notes with the agreed terms and billing records. Keep the invoice on hold if anything is still unclear.</p>
      <div style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
        {review.questions.length > 0 && (
          <ol aria-label="Points to resolve">
            {review.questions.map((question, index) => <li key={index}>{question}</li>)}
          </ol>
        )}
        {review.reports.map((report, index) => (
          <details key={index} open={report.assessment !== 'supported'}>
            <summary style={{ cursor: 'pointer' }}>
              <strong>Check {index + 1} · {report.assessment === 'conflicting' ? 'Figures disagree'
                : report.assessment === 'insufficient' ? 'Evidence needed'
                  : report.assessment === 'supported' ? 'Supported' : 'Review needed'}</strong>
              {' · '}Source {report.source}
            </summary>
            <p style={{ whiteSpace: 'pre-wrap' }}>{report.text}</p>
          </details>
        ))}
      </div>
      <TextArea label="What did you check and how did you resolve it?" value={reason}
        disabled={pending} maxLength={2000} limit={2000} onChange={e => setReason(e.target.value)} />
      <p>The invoice needs approval before it can be issued. Client delivery is a separate step.</p>
      <Button kind="start" disabled={pending || !reason.trim()} onClick={() => void resolve()}>
        {pending ? 'Recording…' : 'Confirm the evidence and continue'}
      </Button>
    </section>
  );
}

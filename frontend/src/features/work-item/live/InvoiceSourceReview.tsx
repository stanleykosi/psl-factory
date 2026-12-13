'use client';

import { useEffect, useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import { Button, Callout, TextArea } from '@/components';

async function readReview(id: number) {
  return (await call(liveApi.GET('/api/v1/work/{work_id}/invoice-source-review', {
    params: { path: { work_id: id } },
  }))).review;
}

export function InvoiceSourceReview({ id, reload }: { id: number; reload: () => Promise<unknown> }) {
  const [review, setReview] = useState<Awaited<ReturnType<typeof readReview>>>();
  const [reason, setReason] = useState('');
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    readReview(id).then(
      value => { if (active) setReview(value); },
      () => { if (active) setMessage('Could not verify the source notes. Check again before continuing.'); },
    );
    return () => { active = false; };
  }, [id, attempt]);

  async function resolve() {
    if (!review || pending || !reason.trim()) return;
    setPending(true);
    try {
      await call(liveApi.POST('/api/v1/work/{work_id}/invoice-source-review', {
        params: { path: { work_id: id }, ...csrfHeader },
        body: { packet_id: review.packet_id, digest: review.digest, reason: reason.trim() },
      }));
      setMessage('Check recorded. Invoice preparation will resume.');
    } catch {
      setMessage('The check could not be confirmed. Reopen the latest notes before trying again.');
    } finally {
      setReview(undefined);
      setReason('');
      setPending(false);
    }
    await reload();
  }

  if (!review) return (
    <Callout kind="warning" className="work-next">
      {message || (review === null ? 'Waiting for the assigned reviewer or Finance Lead to check the invoice sources.' : 'Checking invoice sources…')}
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
      {review.questions.map((question, index) => <p key={index}>{question}</p>)}
      {review.reports.map((report, index) => (
        <div key={index}>
          <strong>Source {report.source} · {report.assessment.replaceAll('_', ' ')}</strong>
          <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{report.text}</p>
        </div>
      ))}
      <TextArea label="What did you check and how did you resolve it?" value={reason}
        disabled={pending} maxLength={2000} limit={2000} onChange={e => setReason(e.target.value)} />
      <p>You will still need to approve and send the invoice separately.</p>
      <Button kind="start" disabled={pending || !reason.trim()} onClick={() => void resolve()}>
        {pending ? 'Recording…' : 'Confirm the evidence and continue'}
      </Button>
    </section>
  );
}

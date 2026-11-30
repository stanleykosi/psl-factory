'use client';

// F-104: approve or reject. The evidence is chosen from the read's own list, nothing preselected; the reason is needed for both
// verdicts. One button per verdict the read offers, in its order; both are off while a write runs or is locked.
import { useState } from 'react';

import { Button, RadioGroup, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { emptyReview, evidenceLabel, REASON_LIMIT, reviewHeld, VERDICT_WORDS, type Readback, type ReviewForm } from './labels';

export function ReviewFormView({ readback, command, idle, pending, lock, onDecide }: { readback: Readback; command: CommandDescriptor; idle: boolean; pending: boolean; lock: string | null; onDecide: (verdict: 'approve' | 'reject', evidenceId: number, reason: string) => void }) {
  const [form, setForm] = useState<ReviewForm>(emptyReview);
  const [pressed, setPressed] = useState<string | null>(null);
  const held = reviewHeld(readback, form);
  const reason = command.disabledReason ?? lock ?? held;
  const press = (verdict: 'approve' | 'reject') => {
    if (reason !== null || !idle) return;
    setPressed(verdict);
    onDecide(verdict, Number(form.evidence), form.reason);
  };
  return (
    <section className="wr-block" aria-label="Review this reference">
      <h3 className="wr-head">Review this reference</h3>
      {readback.review_evidence.length > 0 && (
        <RadioGroup legend="Evidence" options={readback.review_evidence.map((e) => ({ value: String(e.id), label: evidenceLabel(e) }))} value={form.evidence || undefined} onChange={(v) => setForm({ ...form, evidence: v })} />
      )}
      <TextArea label="Reason" limit={REASON_LIMIT} value={form.reason} onChange={(ev) => setForm({ ...form, reason: ev.target.value })} />
      <div className="wr-buttons">
        {readback.review_options.map((verdict) => (
          <Button key={verdict} kind={verdict === 'approve' ? 'primary' : 'secondary'} disabled={!idle || reason !== null} busy={pending && pressed === verdict} busyLabel="Working…" reason={reason} onClick={() => press(verdict)}>
            {VERDICT_WORDS[verdict]}
          </Button>
        ))}
      </div>
    </section>
  );
}

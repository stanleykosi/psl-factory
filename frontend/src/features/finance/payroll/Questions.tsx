'use client';

// SCR-18, Finance's view: questions to HR about one report. "Ask HR a question" is drawn only when the API says the person can ask,
// from the closed topic list (no free text). Each question shows only the buttons its own flags allow. The state of a question is
// read back after every press; nothing is said from the press alone.
import { useCallback, useState } from 'react';

import type { ApiError } from '@/api/errors';
import type { PayrollQuestion, PayrollQuestions } from '@/api/types';
import { Button, Callout, Panel, Select, Tag, useToastWhen } from '@/components';

import { actOnQuestion, askQuestion, readQuestions } from './api';
import { useLoad, usePayrollWrites } from './hooks';
import { PartNote } from './PayrollFrame';

const STATE_WORDS: Record<PayrollQuestion['state'], string> = { recorded: 'Not sent yet', dispatched: 'Sent to HR', answered: 'Answered', received: 'Received', cancelled: 'Cancelled', held: 'On hold', owner_needed: 'Waiting for an owner' };
type Reply = 'staff_basis_confirmed' | 'source_review_needed' | 'more_detail_needed';
type Topic = 'report_coverage' | 'business_unit_basis' | 'staff_source_review';

export function Questions({ caseId, reportId, onDenied }: { onDenied: (error: ApiError) => void; caseId: string; reportId: number }) {
  const read = useCallback(() => readQuestions(caseId, reportId), [caseId, reportId]);
  const { state, reload } = useLoad<PayrollQuestions>(read, onDenied);
  const writes = usePayrollWrites(`${caseId}:questions:${reportId}`, reload, onDenied);
  const [topic, setTopic] = useState<string | undefined>(undefined);
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);
  if (state.status === 'loading') return null;
  if (state.status === 'error') return <PartNote error={state.error} />;
  const q = state.data;
  const busy = writes.pending !== null;
  const stateOf = (id: number) => (fresh: unknown) => (fresh as PayrollQuestions).items.find((x) => x.id === id);

  async function ask() {
    if (!topic) return;
    const { outcome } = await writes.run('ask', (key) => askQuestion(caseId, q.revision, reportId, topic as Topic, key), (made, fresh) => ((fresh as PayrollQuestions).items.some((x) => x.id === made.question_id) ? 'Your question was recorded.' : null));
    if (outcome === 'sent') setTopic(undefined);
  }

  const act = (item: PayrollQuestion, action: 'dispatched' | 'received' | 'cancelled' | { reply: Reply }, done: string, token: string) =>
    void writes.run(`${token}-${item.id}`, () => actOnQuestion(caseId, item.id, q.revision, item.head, action), (_made, fresh) => (stateOf(item.id)(fresh)?.state === (typeof action === 'string' ? action : 'answered') ? done : null));

  return (
    <Panel head="Questions to HR" headingLevel={2} bodyClassName="pr-stack">
      {q.can_ask && (
        <form
          className="pr-form"
          aria-label="Ask HR a question"
          onSubmit={(ev) => {
            ev.preventDefault();
            void ask();
          }}
        >
          <Select label="What do you want to ask" placeholder="Choose a question" options={q.topics.map((t) => ({ value: t.value, label: t.label }))} value={topic} onChange={setTopic} />
          <div className="pr-buttons">
            <Button type="submit" busy={writes.pending === 'ask'} busyLabel="Sending…" disabled={busy || !topic || writes.locked.has('ask')} reason={writes.locked.has('ask') ? 'Check the page before trying again.' : !topic ? 'Choose a question first.' : null}>
              Ask HR a question
            </Button>
          </div>
        </form>
      )}
      {q.report_check_deferred && <p className="pr-note">Waiting for the report check.</p>}
      {q.items.length === 0 ? (
        q.can_ask && <p className="pr-line">No questions yet.</p>
      ) : (
        <ul className="pr-list">
          {q.items.map((item) => (
            <li key={item.id} className="pr-card">
              <div className="pr-cardhead">
                <h3 className="pr-title">{item.question}</h3>
                <Tag tone={item.state === 'answered' || item.state === 'received' ? 'done' : 'waiting'}>{STATE_WORDS[item.state]}</Tag>
              </div>
              {item.reply && <p className="pr-line">{item.reply}</p>}
              {q.deferred_questions.includes(item.id) && <p className="pr-note">Waiting for the report check.</p>}
              <div className="pr-buttons">
                {item.can_send && (
                  <Button kind="secondary" disabled={busy || writes.locked.has(`send-${item.id}`)} busy={writes.pending === `send-${item.id}`} busyLabel="Sending…" onClick={() => act(item, 'dispatched', 'The question was sent to HR.', 'send')}>
                    Send to HR
                  </Button>
                )}
                {item.can_cancel && (
                  <Button kind="secondary" disabled={busy || writes.locked.has(`cancel-${item.id}`)} busy={writes.pending === `cancel-${item.id}`} busyLabel="Cancelling…" onClick={() => act(item, 'cancelled', 'The question was cancelled.', 'cancel')}>
                    Cancel question
                  </Button>
                )}
                {item.can_answer &&
                  q.reply_options.map((o) => (
                    <Button key={o.value} kind="secondary" disabled={busy || writes.locked.has(`reply-${item.id}`)} busy={writes.pending === `reply-${item.id}`} busyLabel="Sending…" onClick={() => act(item, { reply: o.value as Reply }, 'The reply was recorded.', 'reply')}>
                      {o.label}
                    </Button>
                  ))}
                {item.can_receive && (
                  <Button kind="secondary" disabled={busy || writes.locked.has(`receive-${item.id}`)} busy={writes.pending === `receive-${item.id}`} busyLabel="Saving…" onClick={() => act(item, 'received', 'The answer was marked as received.', 'receive')}>
                    Mark as received
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {writes.notice?.kind === 'error' && <Callout kind="problem">{writes.notice.text}</Callout>}
    </Panel>
  );
}

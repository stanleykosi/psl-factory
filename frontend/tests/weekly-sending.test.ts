// 9 Dec 2026 (line 10): where the factory's own sending is not set up, the weekly report page offers the PM's record of the send and the
// client's answer, and shows both once recorded. What is offered is only what the read lists.
import { describe, expect, it } from 'vitest';

import type { LiveWeeklyReport } from '@/api/types';
import { weeklyReportAdapter } from '@/features/workspace/weeklyReportAdapter';

const base = {
  expected_revision: 7, case_revision: 3, selection: { start_at: '2026-11-29T23:00:00Z', end_at: '2026-12-06T23:00:00Z', template_id: 7, content_id: 9 },
  editable_parts: null, draft: null, return_review_id: null, can_correct: false, document_version_id: 3, return_note: null, preview: null,
  review_notes: [], review_verdicts: [], recipients: [], next_action: 'Record that the report was sent to the client.', evidence: [], activity_sources: [],
} as unknown as LiveWeeklyReport;
const ctx = { workId: 5 } as never;
const ids = (r: LiveWeeklyReport) => (weeklyReportAdapter.commands!(r, ctx) as { id: string }[]).map((c) => c.id);
const sending = (over: object) => ({ mode: 'record', can_record_sent: true, record_reason: null, sent: null, can_record_answer: false, answers: [], ...over });

describe('the weekly report when the PM records the send', () => {
  it('offers the record of the send, and no answer until it is recorded', () => {
    const r = { ...base, sending: sending({}) } as LiveWeeklyReport;
    expect(ids(r)).toContain('weekly-report.sent');
    expect(ids(r)).not.toContain('weekly-report.client_answer');
  });

  it('offers the client’s answer once sent, and shows what was recorded', () => {
    const r = { ...base, sending: sending({ can_record_sent: false, can_record_answer: true,
      sent: { to: 'ops@amg.example', how: 'Email', where: null, sent_on: '2026-12-09', by: 'Camala Chelsea', recorded_at: '2026-12-09T09:00:00Z' },
      answers: [{ id: 1, text: 'Thanks, received.', answered_on: '2026-12-09', by: 'Camala Chelsea', recorded_at: '2026-12-09T10:00:00Z' }] }) } as LiveWeeklyReport;
    expect(ids(r)).toContain('weekly-report.client_answer');
    const titles = weeklyReportAdapter.sections(r, ctx).map((s: { title?: string }) => s.title);
    expect(titles).toEqual(expect.arrayContaining(['Sent to the client', 'The client’s answer']));
  });

  it('offers neither where the factory sends the report', () => {
    const r = { ...base, sending: sending({ mode: 'factory', can_record_sent: false }) } as LiveWeeklyReport;
    expect(ids(r)).not.toContain('weekly-report.sent');
  });
});

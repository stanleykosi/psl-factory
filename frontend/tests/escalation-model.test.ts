// F-121: the escalation model's rules without a page: the words, which board is drawn from which read, what is sent from which
// read, and what is refused before any request. The reads are the live-shaped mock's own answers.
import { describe, expect, it } from 'vitest';

import { askedFor, canReview, checkable, escalationCommands, escalationSections, IDS, noteHeld, offeredVerdicts, reasonHeld, recipientsText, sendingWords, verdictWord, type Readback } from '@/features/escalation/escalationModel';

// @ts-expect-error plain ESM module without type declarations
import { escalationLive } from '../mock/escalation-live.mjs';

const read = (id: number): Readback => {
  const [, body] = escalationLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/escalation`), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Readback];
  return structuredClone(body);
};
const flat = (r: Readback, state = 'waiting') => escalationSections(r, { state: state as never }).flatMap((s) => [s.title, ...s.items.map((i) => [i.text, i.label, i.detail, i.tag?.label].filter(Boolean).join(' '))].filter(Boolean)).join('\n');
const ctx = { workId: 7202, revision: 8 };
const byId = (r: Readback, id: string) => escalationCommands(r, ctx).find((c) => c.id === id)!;

describe('the words', () => {
  it('asked for: the client wording only for escalate to Client; other values are shown as the read gives them', () => {
    expect(askedFor('escalate', 'Client')).toBe('Escalate to the client');
    expect(askedFor('escalate', 'PMO')).toBe('Escalate to PMO');
    expect(askedFor('de-escalate', 'CTO')).toBe('De-escalate to CTO');
    expect(askedFor('sideways', 'Moon')).toBe('sideways · Moon');
  });
  it('a verdict has its own word: reject is never returned and return is never declined', () => {
    expect(verdictWord('approve')).toBe('Escalate');
    expect(verdictWord('reject')).toBe('Don’t escalate');
    expect(verdictWord('return')).toBe('Return for rework');
    expect(verdictWord('mystery')).toBe('mystery');
    const r = read(7203);
    expect(flat(r)).toContain('decided not to escalate');
    expect(flat(r)).not.toMatch(/returned/i);
    expect(flat(read(7204))).not.toMatch(/not to escalate|declined/i);
  });
  it('offers only the verdicts the read lists for the role', () => {
    expect(offeredVerdicts(['approve'])).toEqual(['approve']);
    expect(offeredVerdicts(['return', 'approve', 'other'])).toEqual(['approve', 'return']);
    expect(offeredVerdicts([])).toEqual([]);
  });
});

describe('the boards from the read', () => {
  it('investigating: only what is asked for and the next line', () => {
    const text = flat(read(7201));
    expect(text).toContain('Escalate to the client');
    expect(text).toContain('Next: Tola is gathering the facts.');
    expect(text).not.toMatch(/Message|Delivery|Decisions/);
  });
  it('declined: the role, the date and the note in quotes; a null note draws no quote and no placeholder', () => {
    const r = read(7203);
    expect(flat(r)).toMatch(/PMO Lead decided not to escalate on .*: “Their new lead starts Monday\. Ask them directly first\.”/);
    r.history[0].note = null;
    const text = flat(r);
    expect(text).toMatch(/PMO Lead decided not to escalate on [^:“]*$/m);
    expect(text).not.toContain('“');
  });
  it('rework: reads as returned for rework with its note', () => {
    expect(flat(read(7204))).toMatch(/PMO Lead returned this for rework on .*: “Add the contract clause/);
  });
  it('the newest decision by time decides the board, whatever order the read lists', () => {
    const r = read(7203);
    r.history = [{ ...r.history[0], id: 1, verdict: 'return', created_at: '2026-11-27T00:00:00Z' }, { ...r.history[0], id: 2, verdict: 'reject', created_at: '2026-11-25T00:00:00Z' }];
    expect(flat(r)).toContain('returned this for rework');
  });
  it('message: every section exactly as given, the recipients as given; null recipients say so and invent none', () => {
    const r = read(7205);
    const sections = escalationSections(r, { state: 'action_needed' });
    const message = sections.find((s) => s.key === 'message')!;
    expect(message.title).toBe('Message v1');
    expect(message.items.slice(0, 2).map((i) => [i.label, i.text])).toEqual(r.communication!.sections.map((s) => [s.heading, s.text]));
    expect(flat(r)).toContain('Recipients: Amara Nwosu (sponsor), Ifeanyi Obi (finance contact)');
    const hidden = read(7210);
    expect(flat(hidden)).toContain('Recipients not available to you.');
    expect(flat(hidden)).not.toContain('Amara');
  });
  it('review: recipients move to the heading; a reject-only read draws the message and no review', () => {
    const r = read(7206);
    expect(escalationSections(r, { state: 'waiting' }).find((s) => s.key === 'message')!.title).toBe('Message v1 · to Amara Nwosu (sponsor), Ifeanyi Obi (finance contact)');
    expect(canReview(r)).toBe(true);
    r.review_verdicts = ['reject'] as never;
    expect(canReview(r)).toBe(false);
    expect(flat(r)).toContain('Message v1');
  });
  it('receipts: one row each, never Delivered or Verified without a receipt or a verified state', () => {
    const r = read(7207);
    const text = flat(r, 'verified');
    expect(text.match(/Delivery recorded/g)).toHaveLength(1);
    expect(text).toContain('doesn’t resolve the issue');
    expect(text).toContain('Verified');
    expect(flat(r, 'processing')).not.toMatch(/verified/i);
    const none = read(7208);
    expect(none.jobs.length).toBeGreaterThan(0);
    expect(flat(none, 'effect_uncertain')).not.toMatch(/Delivery recorded|Delivered|verified/i);
  });
  it('history lists newest first with role, verdict word, time and note', () => {
    const r = read(7203);
    r.history.push({ ...r.history[0], id: 99, verdict: 'approve', note: null, created_at: '2026-11-20T00:00:00Z' });
    const rows = escalationSections(r, { state: 'waiting' }).find((s) => s.key === 'history')!.items;
    expect(rows[0].text).toMatch(/^PMO Lead · Don’t escalate · /);
    expect(rows[1].text).toMatch(/^PMO Lead · Escalate · /);
    expect(rows[0].detail).toBe('“Their new lead starts Monday. Ask them directly first.”');
  });
  it('a read with no history, message or receipts draws no empty heading', () => {
    expect(escalationSections(read(7201), { state: 'processing' }).map((s) => s.key)).toEqual(['asked']);
  });
});

describe('the writes', () => {
  it('decide: one body with the read id, the role and verdict given, delegated false', () => {
    const r = read(7202);
    const c = byId(r, IDS.decide);
    expect(c.url).toBe('/api/v1/work/7202/escalation');
    for (const verdict of ['approve', 'reject', 'return']) {
      expect(c.body({ role: r.client_decisions[0].role, verdict, note: '' })).toEqual({ action: 'decide_client_action', expected_revision: 8, case_revision: 41, request_id: r.id, role: 'PMO Lead', verdict, note: '', delegated: false });
    }
    expect(c.idempotency.field).toBeNull();
  });
  it('request review: the document version, held when there is none', () => {
    const r = read(7205);
    expect(byId(r, IDS.requestReview).body({})).toEqual({ action: 'request_communication_review', expected_revision: 8, case_revision: 41, version_id: 9101 });
    r.document_version_id = null;
    expect(byId(r, IDS.requestReview).disabledReason).toBeTruthy();
  });
  it('review: a document review on /reviews with the version', () => {
    const r = read(7206);
    const c = byId(r, IDS.review);
    expect(c.url).toBe('/api/v1/work/7202/reviews');
    expect(c.body({ verdict: 'approve', note: '' })).toEqual({ kind: 'document', expected_revision: 8, case_revision: 41, version_id: 9101, verdict: 'approve', note: '' });
  });
  it('check and recover bodies', () => {
    const r = read(7208);
    expect(byId(r, IDS.check).body({})).toEqual({ action: 'check_original_delivery', expected_revision: 8, case_revision: 41 });
    expect(byId(r, IDS.recover).body({ job_id: 9401, operation: 'retry', reason: 'Try again' })).toEqual({ action: 'recover_delivery', expected_revision: 8, case_revision: 41, job_id: 9401, operation: 'retry', reason: 'Try again' });
  });
  it('a read without a token disables every write', () => {
    const r = { ...read(7202), expected_revision: null as never };
    for (const c of escalationCommands(r, ctx)) expect(c.disabledReason).toBe('This can’t be changed right now.');
  });
  it('the note and reason validators', () => {
    expect(noteHeld('approve', '')).toBeNull();
    expect(noteHeld('reject', '   ')).toBe('Add a note to return or refuse');
    expect(noteHeld('return', '')).toBe('Add a note to return or refuse');
    expect(noteHeld('return', 'x')).toBeNull();
    expect(noteHeld('approve', 'x'.repeat(4001))).toMatch(/4000/);
    expect(reasonHeld(' ')).toBe('Add a reason');
    expect(reasonHeld('why')).toBeNull();
  });
  it('check original delivery is drawn only in the two uncertain states', () => {
    expect(checkable('effect_uncertain')).toBe(true);
    expect(checkable('awaiting_reconciliation')).toBe(true);
    expect(checkable('waiting')).toBe(false);
    expect(checkable(undefined)).toBe(false);
  });
});

describe('the send station words (10 Dec 2026)', () => {
  it('recipients: names, none set up, or hidden are three different sentences', () => {
    expect(recipientsText(['Amara Nwosu'])).toBe('Amara Nwosu');
    expect(recipientsText([])).toBe('No recipients are set up for this project yet.');
    expect(recipientsText(null)).toBe('Recipients not available to you.');
  });
  it('sending: plain words for each state, never the work’s technical next step', () => {
    expect(sendingWords({ jobs: [] }, true)).toContain('PM to send the approved note and record it');
    expect(sendingWords({ jobs: [] }, false)).toContain('approved and waiting for the factory to send it');
    expect(sendingWords({ jobs: [{ id: 1, state: 'pending', operations: [] }] }, false)).toContain('The factory is sending the approved note');
    for (const jobs of [[], [{ id: 1, state: 'pending', operations: [] }]]) expect(sendingWords({ jobs }, false)).not.toMatch(/Reserve|configured recipients|Tola is reading/);
  });
  it('escalating needs no note; return and refuse do', () => {
    expect(noteHeld('approve', '')).toBeNull();
    expect(noteHeld('return', '')).not.toBeNull();
    expect(noteHeld('reject', '')).not.toBeNull();
  });
});

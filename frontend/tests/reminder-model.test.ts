// F-100: the reminder model's rules without a page: which draft and dispatch the actions act on, the state words, the follow-up
// lines, unknown money, the exact bodies of the writes, and what the Payments row links to. The reads are the mock's own answers.
import { describe, expect, it } from 'vitest';

import { reminderLink } from '@/features/finance/payments/model';
import {
  activeDraft, cancelBody, checkBody, checkDraft, checkReason, checkReference, confirmBody, draftBody, dispatchLine, dispatchState, dueText, openDispatch, outcomeText, owedText, scheduleIso, sendBlock, sendBody,
  sentCount, setAsideBody, timingLines, validIds,
} from '@/features/finance/reminder/model';
import type { Reminder } from '@/features/finance/reminder/types';

// @ts-expect-error plain ESM module without type declarations
import { REMINDER_PATH, reminderLive, resetReminderLive } from '../mock/reminders-live.mjs';

const ctx = { scenario: undefined, csrfOk: true, persona: 'finance_lead' };
const get = (id: number): Reminder => (reminderLive({ method: 'get', url: new URL(`http://m/api/v1/projects/P-${id}/invoices/${id}/reminder`), ...ctx }) as [number, Reminder])[1];
const post = (id: number, body: object, scenario?: string, tail = '/actions') =>
  reminderLive({ method: 'post', url: new URL(`http://m/api/v1/projects/P-${id}/invoices/${id}/reminder${tail}`), ...ctx, scenario, rawBytes: Buffer.from(JSON.stringify(body)) }) as [number, Record<string, unknown>];
const NOW = Date.parse('2026-11-29T09:00:00Z');

describe('the address', () => {
  it('takes a uuid case and a whole-number issue and nothing else', () => {
    const uuid = '00000000-0000-4000-8000-000000000102';
    expect(validIds(uuid, '34')).toBe(true);
    for (const bad of [['x', '34'], [uuid, 'abc'], [uuid, '0'], [uuid, '-3'], [uuid, '3.5'], [uuid, '34 '], [uuid, '34/../1'], [uuid, '%2e%2e'], [uuid, '12345678901'], ['P-0102', '34'], [`${uuid}/x`, '34'], ['', '']]) expect(validIds(bad[0], bad[1]), bad.join()).toBe(false);
  });
  it('the Payments row links from its ids, and not at all without a reminder, case or issue', () => {
    const row = { reminder_url: '/work/new?invoice=391', case_id: '00000000-0000-4000-8000-000000000102', issue_id: 34, invoice_id: 391 };
    expect(reminderLink(row)).toBe('/finance/payments/' + row.case_id + '/invoices/34/reminder');
    expect(reminderLink({ ...row, reminder_url: null })).toBeUndefined();
    expect(reminderLink({ ...row, issue_id: null } as never)).toBeUndefined();
    expect(reminderLink({ ...row, case_id: '' })).toBeUndefined();
    expect(reminderLink({ ...row, reminder_url: '/elsewhere' })).toBeUndefined();
    expect(reminderLink({ ...row, invoice_id: 392 })).toBeUndefined();
    expect(reminderLink({ ...row, case_id: 'c-1' })).toBeUndefined();
  });
});

describe('the facts', () => {
  it('owed is the amount with its currency and basis; anything unknown reads Unknown, never 0', () => {
    expect(owedText(get(7501).balance)).toBe('₦6,800,000.00 outstanding');
    expect(owedText({ ...get(7501).balance, amount_basis: 'gross_including_tax', owed: '2150.00000000' })).toBe('₦2,150.00 including tax');
    expect(owedText({ ...get(7501).balance, amount_basis: 'net_excluding_tax', owed: '32.25' })).toBe('₦32.25 excluding tax');
    expect(owedText({ due_date: null, currency: 'NGN', amount_basis: 'outstanding', owed: null as never })).toBe('Unknown');
    expect(owedText({ due_date: null, currency: 'NGN', amount_basis: 'outstanding', owed: '' })).toBe('Unknown');
    expect(owedText({ due_date: null, currency: 'NGN', amount_basis: 'outstanding', owed: '12' })).toBe('Unknown');
    expect(owedText(undefined)).toBe('Unknown');
    expect(owedText(get(7509).balance)).toBe('USD 12,000.00 outstanding');
    expect(dueText(get(7509).balance)).toBe('Unknown');
    expect(dueText(get(7501).balance)).toBe('22 Oct 2026');
  });
  it('the follow-up lines come from timing only', () => {
    expect(timingLines(null)).toEqual([]);
    expect(timingLines(get(7507).timing)).toEqual(['Follow-up interval: 7 days', 'Earliest follow-up: 7 Dec 2026']);
    expect(timingLines(get(7509).timing)).toEqual(['Follow-up interval: 14 days', 'Waiting for the original receipt']);
    expect(timingLines({ minimum_days_between: 1, earliest_date: null, awaiting_receipt: false })).toEqual(['Follow-up interval: 1 day']);
  });
  it('the sent count counts dispatches; an empty history is none', () => {
    expect(sentCount(get(7501).history)).toBe(0);
    expect(sentCount(get(7502).history)).toBe(0);
    expect(sentCount(get(7505).history)).toBe(1);
  });
});

describe('which draft and which dispatch', () => {
  it('the draft is the latest item that is neither set aside nor dispatched', () => {
    expect(activeDraft(get(7501).history)).toBeUndefined();
    expect(activeDraft(get(7502).history)?.id).toBe(801);
    expect(activeDraft(get(7504).history)).toBeUndefined();
    expect(activeDraft(get(7510).history)).toBeUndefined();
  });
  it('the open dispatch is the one with no receipt', () => {
    expect(openDispatch(get(7504).history)?.scheduled_for).toBe('2030-11-30T09:00:00Z');
    expect(openDispatch(get(7507).history)).toBeUndefined();
  });
  it('a dispatch with no receipt is never called sent', () => {
    const [scheduled, unconfirmed, delivered] = [7504, 7505, 7507].map((id) => get(id).history[0].dispatch!);
    expect([scheduled, unconfirmed, delivered].map((d) => dispatchState(d, NOW))).toEqual(['scheduled', 'unconfirmed', 'delivered']);
    expect(dispatchLine(unconfirmed, NOW)).toBe('Delivery not confirmed yet');
    expect(dispatchLine(scheduled, NOW)).toMatch(/^Scheduled for 30 Nov 2030/);
    expect(dispatchLine(delivered, NOW)).toMatch(/^Delivered · MBX-0001 · 25 Nov 2026/);
    // a send time that has passed is not confirmed, and a not-delivered receipt says so
    expect(dispatchState({ ...scheduled, scheduled_for: '2026-11-01T09:00:00Z' }, NOW)).toBe('unconfirmed');
    expect(dispatchState({ ...delivered, receipt: { ...delivered.receipt!, delivered: false } }, NOW)).toBe('not_delivered');
  });
});

describe('what blocks sending', () => {
  it('a missing revision, the hold text and a missing recipient each stop it', () => {
    expect(sendBlock(get(7502))).toBeNull();
    expect(sendBlock({ ...get(7502), revision: undefined as never })).toMatch(/current version/);
    expect(sendBlock(get(7503))).toBe('No sender is configured for reminders');
    expect(sendBlock(get(7508))).toBe('No recipient is set up for this invoice');
  });
});

describe('the bodies of the writes', () => {
  it('are exactly the contract’s keys', () => {
    expect(draftBody(3, 'S', 'M', null, false)).toEqual({ revision: 3, subject: 'S', message: 'M', attachment_id: null, attachment_checked: false });
    expect(sendBody(5, 3)).toEqual({ action: 'send', draft_id: 5, revision: 3 });
    expect(sendBody(5, 3, '2030-11-30T08:00:00.000Z')).toEqual({ action: 'send', draft_id: 5, revision: 3, scheduled_for: '2030-11-30T08:00:00.000Z' });
    expect(setAsideBody(5, 3, 'why')).toEqual({ action: 'set_aside', draft_id: 5, revision: 3, reason: 'why' });
    expect(cancelBody(9, 3)).toEqual({ action: 'cancel_schedule', dispatch_id: 9, revision: 3 });
    expect(checkBody(9)).toEqual({ action: 'check_mailbox', dispatch_id: 9 });
    expect(confirmBody(9, 3, 61, true, 'R-1')).toEqual({ action: 'confirm', dispatch_id: 9, revision: 3, evidence_id: 61, delivered: true, reference: 'R-1' });
  });
  it('a schedule is an ISO date-time in Lagos time, or nothing', () => {
    expect(scheduleIso('2030-11-30T09:00')).toBe('2030-11-30T08:00:00.000Z');
    for (const bad of ['', '2030-11-30', '30 Nov 2030', '2030-13-40T09:00']) expect(scheduleIso(bad), bad).toBeUndefined();
  });
  it('the typed text is checked before anything is sent', () => {
    expect(checkDraft('', 'x').subject).toBeDefined();
    expect(checkDraft('  ', 'x').subject).toBeDefined();
    expect(checkDraft('s', '').message).toBeDefined();
    expect(checkDraft('x'.repeat(181), 'm').subject).toBeDefined();
    expect(checkDraft('x'.repeat(180), 'm'.repeat(10000))).toEqual({ subject: undefined, message: undefined });
    expect(checkReason('')).toBeDefined();
    expect(checkReason(' ')).toBeDefined();
    expect(checkReason('x'.repeat(1001))).toBeDefined();
    expect(checkReason('x'.repeat(1000))).toBeUndefined();
    expect(checkReference('')).toBeDefined();
    expect(checkReference('x'.repeat(161))).toBeDefined();
  });
});

describe('what a write did is told from the re-read', () => {
  it('a send is sent only when the read shows the dispatch', () => {
    resetReminderLive();
    const before = get(7502);
    expect(outcomeText('send', before, NOW)).toMatchObject({ ok: false });
    expect(post(7502, sendBody(801, before.revision))[0]).toBe(200);
    expect(outcomeText('send', get(7502), NOW)).toEqual({ ok: true, text: 'Sent. Delivery not confirmed yet.' });
  });
  it('set aside, cancel and record each need the read to show it', () => {
    resetReminderLive();
    expect(outcomeText('set_aside', get(7502), NOW).ok).toBe(false);
    expect(post(7502, setAsideBody(801, 12, 'Client is paying this week'))[0]).toBe(200);
    expect(outcomeText('set_aside', get(7502), NOW)).toEqual({ ok: true, text: 'Set aside, nothing was sent' });
    expect(outcomeText('confirm', get(7505), NOW).ok).toBe(false);
    expect(outcomeText('cancel_schedule', get(7504), NOW).ok).toBe(false);
  });
});

describe('the mock refuses what the contract refuses', () => {
  it('serves nothing for another invoice, another persona or a bad body, and a stale revision is 409', () => {
    resetReminderLive();
    expect(REMINDER_PATH.test('/api/v1/projects/P-7501/invoices/7501/reminder/actions')).toBe(true);
    expect(reminderLive({ method: 'get', url: new URL('http://m/api/v1/projects/P-7501/invoices/7502/reminder'), ...ctx })[0]).toBe(404);
    expect(reminderLive({ method: 'get', url: new URL('http://m/api/v1/projects/P-7501/invoices/7501/reminder'), ...ctx, persona: 'pm' })[0]).toBe(403);
    expect(post(7502, { ...sendBody(801, 12), extra: 1 })[0]).toBe(400);
    expect(post(7502, sendBody(801, 11))[0]).toBe(409);
    expect(post(7502, setAsideBody(801, 12, ''))[0]).toBe(422);
    expect(post(7503, sendBody(801, 12))[0]).toBe(422);
    expect(post(7502, sendBody(801, 12, '2030-11-30T08:00:00.000Z'))[0]).toBe(200);
    expect(post(7508, sendBody(801, 12, '2030-11-30T08:00:00.000Z'))[0]).toBe(422);
    expect(post(7501, draftBody(12, 'S', 'M', null, false), undefined, '')[0]).toBe(201);
    expect(post(7501, draftBody(12, 'S', 'M', null, false), undefined, '')[0]).toBe(409);
  });
});

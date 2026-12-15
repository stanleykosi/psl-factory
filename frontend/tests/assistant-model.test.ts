import { describe, expect, it } from 'vitest';

import { badgeState, CANT_TEXT, CHANGED_TEXT, fileHref, handoff, HELD_TEXT, internalHref, isWorking, messageState, workspaceHref } from '@/features/assistant/model';
import { watWords } from '@/features/assistant/labels';

describe('badgeState (list status badge)', () => {
  it.each([
    ['queued', 'working'],
    ['running', 'working'],
    ['RUNNING', 'working'],
    ['answered', 'answered'],
    ['held', 'cant'],
    ['source_changed', 'cant'],
    [null, undefined],
    ['drafted', undefined],
    ['something_new', undefined],
    ['', undefined],
  ])('%s gives %s', (status, badge) => {
    expect(badgeState(status)).toBe(badge);
  });
});

describe('messageState (one card per message)', () => {
  const base = { answer: null, draft_url: null };
  it.each([
    ['queued', { kind: 'working', phase: 'waiting' }, {}],
    ['running', { kind: 'working', phase: 'running' }, {}],
    ['Running', { kind: 'working', phase: 'running' }, {}],
    ['answered', { kind: 'answered', answer: 'It is done.' }, { answer: 'It is done.' }],
    ['answered', { kind: 'drafted', answer: 'It is done.' }, { answer: 'It is done.', draft_url: '/work/new/?assistant_turn=x' }],
    ['held', { kind: 'cant', text: HELD_TEXT }, { answer: 'internal reason that must not show' }],
    ['source_changed', { kind: 'cant', text: CHANGED_TEXT, askAgain: true }, { answer: 'stale words' }],
    ['mystery', { kind: 'cant', text: CANT_TEXT }, { answer: 'words' }],
    ['answered', { kind: 'cant', text: CANT_TEXT }, { answer: '' }],
    ['answered', { kind: 'cant', text: CANT_TEXT }, { answer: '   ' }],
  ])('%s with %j gives %j', (status, expected, patch) => {
    expect(messageState({ status, ...base, ...patch })).toEqual(expected);
  });

  it('a draft link without an answered status is not a draft', () => {
    expect(messageState({ status: 'held', answer: 'x', draft_url: '/work/new/' }).kind).toBe('cant');
  });

  it('isWorking is true only for queued or running', () => {
    expect(isWorking([{ status: 'answered' }, { status: 'Queued' }])).toBe(true);
    expect(isWorking([{ status: 'answered' }, { status: 'held' }, { status: 'nonsense' }])).toBe(false);
  });
});

describe('internalHref (a source is a link only for a known same-origin path)', () => {
  it.each([
    ['/work/12/', '/work/12'],
    ['/work/1/', '/work/1'],
    ['/work/1', '/work/1'],
    ['/projects/00000000-0000-4000-8000-000000009601/', '/projects/00000000-0000-4000-8000-000000009601'],
    ['/projects/P-0012/', '/projects/P-0012'],
  ])('%s maps to %s', (url, href) => expect(internalHref(url)).toBe(href));

  it.each([
    'https://x',
    'http://x/work/1/',
    '//x',
    '//x/work/1/',
    '/\\x',
    '\\\\x',
    'javascript:alert(1)',
    'JAVASCRIPT:alert(1)',
    ' /work/1/',
    '/work/1/ ',
    '/work/1/?next=https://x',
    '/work/1/#x',
    '/work/%2e%2e/',
    '/work/../admin/',
    '/work/abc/',
    '/admin/',
    '/projects/not-an-id/',
    'work/1/',
    '',
    null,
    undefined,
  ])('%j is never a link', (url) => expect(internalHref(url as string)).toBeUndefined());
});

describe('structured result links', () => {
  const key = 'a0000000-0000-4000-8000-000000009605';
  const api = '/api/v1/assistant/turns/' + key + '/download';
  it('permits only exact PMO work outputs and current bid attachment routes', () => {
    const original = '/cases/' + key + '/rfp/intake/17/attachment';
    const template = '/api/v1/projects/' + key + '/issues/template';
    const work = '/api/v1/work/42/';
    for (const path of [original, template, work + 'sow/pdf', work + 'emergency/report.pdf', work + 'bid-submission/pdf/8']) {
      expect(fileHref(path, key)).toBe(path);
      expect(fileHref(path + '?token=1', key)).toBeUndefined();
      expect(fileHref(path + '/extra', key)).toBeUndefined();
      expect(fileHref('https://foreign.example' + path, key)).toBeUndefined();
      expect(workspaceHref(path)).toBeUndefined();
    }
    expect(fileHref(original + '/', key)).toBe(original);
    for (const path of [
      original.replace(key, 'not-a-uuid'), template.replace(key, 'not-a-uuid'), original.replace('/17/', '/0/'),
      work + 'bid-submission/pdf/0', work + 'bid-submission/pdf/abc', work + 'sow/send',
      work + 'emergency/reportXpdf', '/api/v1/work/0/sow/pdf', template.replace('template', 'import'),
    ]) expect(fileHref(path, key)).toBeUndefined();
  });
  it('permits only an approved route and the workbook for this turn', () => {
    expect(workspaceHref('/work/31/')).toBe('/work/31');
    expect(workspaceHref('/finance/reports?case=' + key)).toBe('/finance/reports?case=' + key);
    expect(workspaceHref('/projects/' + key + '/money')).toBe('/projects/' + key + '/money');
    expect(workspaceHref('/received-bids/' + key)).toBe('/received-bids/' + key);
    expect(workspaceHref('/finance/reports?case=' + key + '&period=2026-11&prepare=1')).toContain('prepare=1');
    expect(fileHref(api, key)).toBe(api);
    const invoice = api.replace('/download', '/invoice.pdf');
    expect(fileHref(invoice, key)).toBe(invoice);
    expect(fileHref(invoice, key.replace('605', '606'))).toBeUndefined();
    const payment = '/finance/payments/' + key + '/invoices/27/';
    expect(workspaceHref(payment + 'reminder')).toBe(payment + 'reminder');
    expect(workspaceHref(payment + 'record')).toBe(payment + 'record');
    expect(workspaceHref(payment + 'release')).toBeUndefined();
    expect(workspaceHref(payment + 'reminder/extra')).toBeUndefined();
    expect(workspaceHref(payment.replace(key, 'invalid') + 'reminder')).toBeUndefined();
    expect(workspaceHref(payment.replace('/27/', '/0/') + 'reminder')).toBeUndefined();
    expect(workspaceHref(payment + 'reminder?redirect=elsewhere')).toBeUndefined();
    const original = '/assistant/turns/' + key + '/finance-original';
    expect(fileHref(original, key)).toBe(original);
    expect(fileHref(original, key.replace('605', '606'))).toBeUndefined();
    expect(fileHref(original + '?case=1', key)).toBeUndefined();
    expect(workspaceHref(original)).toBeUndefined();
    const proof = '/api/v1/projects/' + key + '/invoices/4/payments/7/proof/';
    expect(fileHref(proof + 'verification', key)).toBe(proof + 'verification');
    expect(fileHref(proof + 'other', key)).toBeUndefined();
    expect(fileHref(api, key.replace('605', '606'))).toBeUndefined();
    expect(fileHref(api + '?share=true', key)).toBeUndefined();
  });
  it.each([
    '/finance', '/finance/foo', '/received-bids', '/work/new', '/projects/not-a-project', '/work/28/unsupported',
    '//bad.example', 'javascript:alert(1)', '/api/v1/me', 'https://bad.example/finance',
    '/finance/../admin', '/finance/%2e%2e/admin', '/finance/%2f%2fbad.example',
    '/finance?next=/admin', '/work?jump=%2F%2Fbad.example', '/work?jump=%252F%252Fbad.example', '/admin',
  ])('rejects %s as both an action and a download', (url) => {
    expect(workspaceHref(url)).toBeUndefined();
    expect(fileHref(url, key)).toBeUndefined();
  });
});

describe('assistant handoff metadata', () => {
  const id = 'a0000000-0000-4000-8000-000000009605';
  const other = 'b0000000-0000-4000-8000-000000009605';
  const target = (transfer_url: string | null) => handoff({ id, transfer_url });
  it('offers only a transfer for the exact current turn or opens an existing conversation', () => {
    expect(target('/api/v1/assistant/turns/' + id + '/transfer')).toBe('offer');
    expect(target('/assistant/' + other + '/')).toBe('/assistant/' + other);
    for (const path of [null, '/api/v1/assistant/turns/' + other + '/transfer', '/assistant/not-a-uuid', '/assistant/' + id + '?next=x', '//example.com/assistant/' + id]) {
      expect(target(path)).toBeUndefined();
    }
  });
});

describe('watWords', () => {
  it('writes a moment in WAT and an unknown one as Not provided', () => {
    expect(watWords('2026-11-26T09:00:00Z')).toBe('26 Nov 10:00 WAT');
    expect(watWords(null)).toBe('Not provided');
    expect(watWords(undefined)).toBe('Not provided');
    expect(watWords('nonsense')).toBe('Not provided');
  });
});

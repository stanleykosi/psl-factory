import { describe, expect, it } from 'vitest';

import { badgeState, CANT_TEXT, CHANGED_TEXT, HELD_TEXT, internalHref, isWorking, messageState, turnIdOf } from '@/features/assistant/model';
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

describe('turnIdOf', () => {
  const id = 'a0000000-0000-4000-8000-000000009605';
  it('is the message id, or the one the draft link names', () => {
    expect(turnIdOf({ id, draft_url: null, transfer_url: null })).toBe(id);
    const other = 'b0000000-0000-4000-8000-000000009605';
    expect(turnIdOf({ id, draft_url: `/work/new/?definition=planning&assistant_turn=${other}`, transfer_url: null })).toBe(other);
    expect(turnIdOf({ id, draft_url: '/work/new/?assistant_turn=not-a-uuid', transfer_url: null })).toBe(id);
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

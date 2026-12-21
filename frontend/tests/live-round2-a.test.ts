import { describe, expect, it } from 'vitest';

import type { LiveWorkItem } from '@/api/types';
import { plainLineTitle } from '@/features/start-work/labels';
import { headerSubtitle, plainBlocker } from '@/features/work-item/live/LiveWorkItemView';

// 10 Dec 2026, live round 2 (group A): the work header names the project and its real PM, not the person the work waits on.
const item = (over: Partial<LiveWorkItem>) => ({ reference: 'LENDORA-2026-12-09', owner: 'Kosisochukwu Alimba', project: null, ...over }) as unknown as LiveWorkItem;

describe('work header', () => {
  it('shows the project, client and the project’s PM; the waiting person is labelled as waiting', () => {
    const text = headerSubtitle(item({ project: { title: 'Lendora · loan management platform', client: 'Lendora Ltd', pm: 'Camala Chelsea' } }));
    expect(text).toBe('Lendora · loan management platform · Lendora Ltd · PM Camala Chelsea · Waiting on Kosisochukwu Alimba');
    expect(text).not.toMatch(/LENDORA-2026/);
  });
  it('never calls the waiting person the PM, and says nothing twice when they are the PM', () => {
    expect(headerSubtitle(item({ project: { title: 'Lendora', client: null, pm: null } }))).toBe('Lendora · Waiting on Kosisochukwu Alimba');
    expect(headerSubtitle(item({ owner: 'Camala Chelsea', project: { title: 'Lendora', client: null, pm: 'Camala Chelsea' } }))).toBe('Lendora · PM Camala Chelsea');
  });
  it('falls back to the reference only when the read has no project', () => {
    expect(headerSubtitle(item({ owner: null }))).toBe('LENDORA-2026-12-09');
  });
  it('drops a code such as STALE_VERSION from a hold', () => {
    expect(plainBlocker('STALE_VERSION: The issue changed since this work last read it.')).toBe('The issue changed since this work last read it.');
    expect(plainBlocker('Current configured supplied evidence required')).not.toMatch(/configured supplied/);
    expect(plainBlocker('No owner yet. The project’s PM sets the owner.')).toBe('No owner yet. The project’s PM sets the owner.');
  });
});

describe('Start menu line names', () => {
  it.each([
    ['engagement/v1', 'Engagement identity and planning handoff', 'Log an engagement'],
    ['planning/v1', 'Planning and delivery handoff', 'Plan a project'],
    ['pmo-minutes/v1', 'Formal minutes and action handoff', 'Minutes from a meeting'],
    ['pmo-escalation/v1', 'Escalation decisions and verified communication', 'Escalate an issue'],
    ['pmo-weekly-report/v1', 'Reviewed weekly client report', 'Weekly client report'],
    ['delivery-release/v1', 'Delivery gates and release evidence', 'Release readiness'],
  ])('%s reads plainly', (key, title, plain) => expect(plainLineTitle({ key, title })).toBe(plain));
  it('keeps the server’s title for a line with no plain name', () => expect(plainLineTitle({ key: 'x/v1', title: 'Something' })).toBe('Something'));
});

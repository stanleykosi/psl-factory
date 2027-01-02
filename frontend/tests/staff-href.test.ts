import { describe, expect, it } from 'vitest';

import { staffHref } from '@/shell/staffHref';

const id = '72ddd360-61ef-4fc8-b410-4b5d4c2c4ceb';
const turn = 'b0000000-0000-4000-8000-000000009605';

describe('staff links', () => {
  it('names a bid by its id only when a PM is to be named', () => {
    expect(staffHref('/my-work?queue=unassigned&assign=9')).toBeUndefined();
    expect(staffHref('/projects/' + id + '?assign=' + id)).toBeUndefined();
  });
  it('opens Who does what on the project an alert names, and no other parameter', () => {
    const setup = '/setup/who-does-what';
    expect(staffHref(setup + '?workspace=' + id)).toBe(setup + '?workspace=' + id);
    expect(staffHref(setup + '?workspace=9')).toBeUndefined();
    expect(staffHref(setup + '?case=' + id)).toBeUndefined();
  });
  it('requires both scope and period for an asset schedule', () => {
    const assets = '/finance/reports/assets';
    expect(staffHref(assets)).toBeUndefined();
    expect(staffHref(assets + '?case=' + id)).toBeUndefined();
    expect(staffHref(assets + '?period=2026-11')).toBeUndefined();
    const link = assets + '?case=' + id + '&period=2026-11';
    expect(staffHref(link)).toBe(link);
  });
  it.each([
    '/work/31', '/work/31/decide?task=2', '/work/31/respond?task=17', '/work/31/history',
    '/assistant?agent=tola&process=P63&track=1', '/assistant?agent=chidi&process=F45',
    '/assistant/' + id, '/assistant/' + id + '?assistant_turn=' + turn, '/setup/templates',
    '/projects/' + id, '/projects/' + id + '/accounts', '/projects/' + id + '/documents/7',
    '/projects/' + id + '/payroll/reports/8', '/received-bids/' + id, '/finance/invoices/' + id + '/9',
    '/finance/reports?case=' + id + '&period=2026-11&generate=management_accounts&prepare=1',
    '/finance/reports?case=' + id + '&period=2026-11&report=14', '/finance/month-end?period=2026-11',
    '/my-work?queue=active&line=pmo-finance%2Fv1', '/my-work?queue=unassigned&assign=' + id,
  ])('preserves the exact destination %s', (url) => expect(staffHref(url)).toBe(url));

  it.each([
    ['/factory/processes/F01/source/', '/assistant?agent=chidi&process=F01'],
    ['/factory/processes/P63/track/', '/assistant?agent=tola&process=P63&track=1'],
    ['/setup/' + id + '/roles/', '/setup/roles'],
    ['/setup/' + id + '/people/9/primary-role/', '/setup/staff/9'],
    ['/setup/' + id + '/people/9/team-scope/', '/setup/staff/9'],
    ['/work/31/', '/work/31'],
    ['/work/31/decision/', '/work/31/decide'],
    ['/work/31/decision/?task=2', '/work/31/decide?task=2'],
    ['/assistant/' + id + '/', '/assistant/' + id],
    ['/projects/' + id + '/templates/', '/setup/templates'],
    ['/projects/' + id + '/journey/', '/projects/' + id],
    ['/cases/' + id + '/rfp/', '/received-bids/' + id],
    ['/cases/' + id + '/documents/review/7/', '/projects/' + id + '/documents/7'],
    ['/cases/' + id + '/finance/settlement/#invoice-4', '/projects/' + id + '/money'],
    ['/cases/' + id + '/finance/reminders/8/', '/finance/payments/' + id + '/invoices/8/reminder'],
    ['/cases/' + id + '/finance/invoices/8/payments/new/', '/finance/payments/' + id + '/invoices/8/record'],
  ])('translates old record %s to the corresponding page', (old, target) => expect(staffHref(old)).toBe(target));

  it.each([
    '/factory/processes/F46/source/', '/factory/processes/F02/track/?agent=tola',
    '/finance/payments/' + id + '/invoices/12345678901/reminder',
    null, '', '//evil.test', 'https://example.com/work/31', '/factory/new/', '/work/0', '/work/31/approve',
    '/work/31/decision/?task=0', '/work/31/decide?task=1&task=2', '/work/31?next=x', '/work/31/%2e%2e',
    '/work/31/decide?task=2&redirect=elsewhere', '/assistant/' + id + '?assistant_turn=abc',
    '/assistant?agent=chidi&process=P01', '/assistant?agent=tola&process=P64', '/assistant?agent=tola&track=1',
    '/assistant?agent=chidi&process=F46', '/assistant?agent=chidi&process=F00', '/assistant?agent=zainab&process=P01',
    '/projects/' + id + '/no-such-tab', '/projects/' + id + '/payroll/reports/0', '/cases/bad/rfp/',
    '/assistant/turns/' + turn + '/finance-original', '/api/v1/assistant/turns/' + turn + '/transfer',
    '/cases/' + id + '/files/8/', '/work/31/invoice-proof/8/', '/api/v1/projects/' + id + '/finance-readings/8',
  ])('keeps unknown destinations, downloads and actions out of navigation (%s)', (url) => {
    expect(staffHref(url)).toBeUndefined();
  });
});

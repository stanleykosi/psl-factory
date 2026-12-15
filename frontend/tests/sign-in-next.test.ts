import { describe, expect, it } from 'vitest';

import { safeNext } from '@/shell/signInNext';

describe('safeNext: only a page of this app, never another place', () => {
  it.each([
    'https://evil.example',
    'https://evil.example/my-work',
    '//evil.example',
    '///evil.example',
    '/\\evil.example',
    '\\\\evil.example',
    '/my-work\\..\\evil',
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    ' /my-work',
    '/my-work ',
    '\t/my-work',
    '/my-work\n/evil',
    '/my-work\r',
    '/my-work\u0000',
    '/%2F%2Fevil.example',
    '/%2f%2fevil.example',
    '/my-work%0d%0aSet-Cookie:x=1',
    '/%5Cevil.example',
    '/my-work/%2e%2e/api/v1/me',
    '/my-work/../api/v1/me',
    '/my-work/./../../accounts/login/',
    '/projects/..',
    '/api/v1/me',
    '/api',
    '/received-bids',
    '/received-bids/not-a-uuid',
    '/received-bids/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f/extra',
    '/received-bids/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f?next=/admin',
    '/assistant/7',
    '/work/new/',
    '/work/31/invoice-proof/3',
    '/accounts/login/',
    '/accounts/recovery/link/',
    '/getting-started/',
    '/sign-in',
    '/sign-in?next=/my-work',
    '/staff/join/',
    '/MY-WORK',
    '/my-workshop',
    '/%',
    '/my-work%',
    'my-work',
    '',
    '?next=/my-work',
    `/my-work/${'a'.repeat(2048)}`,
    null,
    undefined,
    42,
    ['/my-work'],
    {},
  ])('rejects %j', (value) => {
    expect(safeNext(value)).toBeNull();
  });

  it.each(['/', '/my-work', '/my-work/', '/projects/P-0101?tab=money', '/projects/P-0101/money#top', '/clients', '/work/W-1001', '/exceptions', '/finance/month-end?period=2026-10', '/notifications?q=pay', '/settings/alerts', '/setup/rules', '/overview', '/assistant', '/projects?q=a%20b'])(
    'accepts %s unchanged',
    (value) => {
      expect(safeNext(value)).toBe(value);
    },
  );

  it('restores the exact received bid, decision or conversation after sign-in', () => {
    expect(safeNext('/received-bids/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f')).toBe('/received-bids/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f');
    expect(safeNext('/cases/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f/rfp/')).toBe('/received-bids/6c2f1d3e-1a4b-4b8e-9d0a-0a1b2c3d4e5f');
    expect(safeNext('/work/12/decision/?task=9')).toBe('/work/12/decide?task=9');
    expect(safeNext('/factory/processes/F07/track/')).toBe('/assistant?agent=chidi&process=F07&track=1');
    expect(safeNext('/assistant/96000000-0000-4000-8000-000000009607/')).toBe('/assistant/96000000-0000-4000-8000-000000009607');
  });

  it('accepts a value of exactly 2048 characters and rejects one more', () => {
    const exact = `/my-work?q=${'a'.repeat(2048 - '/my-work?q='.length)}`;
    expect(exact).toHaveLength(2048);
    expect(safeNext(exact)).toBe(exact);
    expect(safeNext(`${exact}a`)).toBeNull();
  });
});

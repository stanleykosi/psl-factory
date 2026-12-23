import { describe, expect, it } from 'vitest';
import { destination } from '@/shell/destination';
import { contentPolicy } from '@/proxy';
import { mappingReview } from '@/features/finance/mappingReview';
import { scheduleReview, type SchedulesRead } from '@/features/finance/schedules-stations/model';

describe('response and navigation boundaries', () => {
  it('refuses missing, malformed or conflicting confirmation tokens', () => {
    const context = { expected_revision: 3, case_revision: 6, source_head_id: 2,
      confirm: { can: true, work_revision: 3, mapping_id: 9, source_version: 1, review_fingerprint: 'e'.repeat(64) } };
    const read = (value: unknown) => scheduleReview(value as SchedulesRead);
    expect(read(context)).toEqual({ work_revision: 3, case_revision: 6, source_head_id: 2, mapping_id: 9, source_version: 1, review_fingerprint: 'e'.repeat(64) });
    expect(read({ ...context, confirm: { can: true } })).toBeNull();
    expect(read({ ...context, mapping_id: 7 })).toBeNull();
    expect(read({ ...context, expected_revision: 4 })).toBeNull();
    expect(mappingReview({ ...context.confirm, review_fingerprint: 'bad' })).toBeNull();
  });

  it.each(['javascript:alert(1)', '//other.test', '/\\other.test', '/%2Fother.test', '/a/../b', 'https://user@host.test'])('refuses %s', url => {
    expect(destination(url)).toBeNull();
    expect(destination(url, 'web')).toBeNull();
  });

  it('limits consent to the provider and keeps application routes local', () => {
    expect(destination('/work/3')).toBe('/work/3');
    expect(destination('https://other.test')).toBeNull();
    expect(destination('https://appcenter.intuit.com.evil.test/connect/oauth2', 'consent')).toBeNull();
    expect(destination('https://appcenter.intuit.com/connect/oauth2?state=x', 'consent')).toBeTruthy();
  });

  it('permits nonce-bearing production bootstraps and local workers without unrestricted scripts', () => {
    const csp = contentPolicy('test', false);
    for (const rule of ["default-src 'self'", "object-src 'none'", "frame-ancestors 'none'", "form-action 'self'", "base-uri 'self'", "worker-src 'self' blob:"]) expect(csp).toContain(rule);
    const scripts = csp.split('; ').find(part => part.startsWith('script-src '));
    expect(scripts).toContain("'nonce-test' 'strict-dynamic'");
    expect(scripts).not.toMatch(/'unsafe-inline'|'unsafe-eval'/);
    expect(contentPolicy('different', false)).not.toContain("'nonce-test'");
  });
});

// @vitest-environment jsdom
// 12 Dec 2026 (production): the SOW review showed "Reading the SOW…" for ever. The panel polls faster than /sow answers on the
// slower server, and each new readback used to discard the read still in flight.
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { useStationReads } from '@/features/costing/stationReads';

const SOW = { can_record: false, total: '₦12,906,000', split: null, overview: null, prepared_by: 'PMO Member' };

function slowSow() {
  const answers: Array<() => void> = [];
  const stub = vi.fn((input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    if (!url.includes('/sow')) return Promise.resolve(new Response('{}', { status: 404 }));
    return new Promise<Response>((resolve) => {
      answers.push(() => resolve(new Response(JSON.stringify(SOW), { status: 200, headers: { 'content-type': 'application/json' } })));
    });
  });
  vi.stubGlobal('fetch', stub);
  return answers;
}

afterEach(() => vi.unstubAllGlobals());

describe('useStationReads', () => {
  it('keeps the SOW when a new readback arrives before the SOW answers', async () => {
    const answers = slowSow();
    const { result, rerender } = renderHook(({ read }) => useStationReads(7, read, 'review'), { initialProps: { read: { poll: 1 } as unknown } });
    await waitFor(() => expect(answers.length).toBe(1));
    rerender({ read: { poll: 2 } });                    // the panel polled again: a new readback object
    await waitFor(() => expect(answers.length).toBe(2));
    await act(async () => answers[0]());                // the first, slow answer arrives after the poll
    await waitFor(() => expect(result.current.sow?.total).toBe('₦12,906,000'));
  });

  it('drops a late answer for a different work item', async () => {
    const answers = slowSow();
    const read = {};
    const { result, rerender } = renderHook(({ id }) => useStationReads(id, read, 'review'), { initialProps: { id: 7 } });
    await waitFor(() => expect(answers.length).toBeGreaterThan(0));
    const first = answers.length;
    rerender({ id: 8 });
    await act(async () => { for (const answer of answers.slice(0, first)) answer(); });                // work 7's answer arrives after switching to work 8
    expect(result.current.sow).toBeNull();
  });
});

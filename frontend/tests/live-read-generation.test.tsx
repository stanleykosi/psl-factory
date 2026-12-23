// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { useLiveWorkItem } from '@/features/work-item/live/useLiveWorkItem';

afterEach(() => vi.unstubAllGlobals());

it('ignores a slow 200 after a newer work item read is denied, even if fetch ignores abort', async () => {
  let finish!: (response: Response) => void;
  const slow = new Promise<Response>((resolve) => { finish = resolve; });
  const fetcher = vi.fn<(request: Request) => Promise<Response>>()
    .mockReturnValueOnce(slow)
    .mockResolvedValueOnce(Response.json({ code: 'forbidden', message: 'Unavailable' }, { status: 403 }));
  vi.stubGlobal('fetch', fetcher);
  const { result, unmount } = renderHook(() => useLiveWorkItem(123));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  await act(async () => { await result.current.reload(); });
  expect(result.current.state).toMatchObject({ status: 'error', error: { status: 403 } });
  expect(fetcher.mock.calls[0][0].signal.aborted).toBe(true);
  await act(async () => {
    finish(Response.json({ id: 123, state: 'verified' }));
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(result.current.state).toMatchObject({ status: 'error', error: { status: 403 } });
  unmount();
});

it('does not verify an old read after another item request starts', async () => {
  const item = { id: 123, case_id: 'case', revision: 1, case_revision: 2, state: 'ready', panels: [], actions: [] };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json(item)));
  const { result } = renderHook(() => useLiveWorkItem(123));
  await waitFor(() => expect(result.current.state.status).toBe('ready'));
  let finish!: (value: boolean) => void;
  const wait = new Promise<boolean>(resolve => { finish = resolve; });
  const verify = vi.fn(() => wait);
  await act(async () => {
    const previous = result.current.reload(verify);
    await vi.waitFor(() => expect(verify).toHaveBeenCalledOnce());
    await result.current.reload();
    finish(true);
    expect(await previous).toBeNull();
  });
});

it('discards tracking as soon as the authorized link disappears', async () => {
  const { useLiveTracking } = await import('@/features/work-item/live/useLiveTracking');
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ work_id: 123, private: true })));
  const denied = vi.fn(), at = new Date();
  const { result, rerender } = renderHook(({ url }: { url: string | null }) => useLiveTracking(123, url, at, denied, 1),
    { initialProps: { url: '/api/v1/work/123/tracking' as string | null } });
  await waitFor(() => expect(result.current.tracking).toBeTruthy());
  rerender({ url: null });
  expect(result.current.tracking).toBeNull();
  await result.current.retry();
  expect(fetch).toHaveBeenCalledOnce();
});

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

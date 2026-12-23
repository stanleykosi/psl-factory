// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { errorFromResponse } from '@/api/errors';
import { usePayrollWrites } from '@/features/finance/payroll/hooks';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

afterEach(resetScopedWriteLocks);

it('retains the original payroll operation across a 503 and remount without a second write', async () => {
  const reload = vi.fn(async () => null);
  const send = vi.fn(async (key: string) => {
    expect(key).toBeTruthy();
    throw errorFromResponse(503, { code: 'unavailable', message: 'Unavailable' });
  });
  const open = () => renderHook(() => usePayrollWrites('case-1', reload, vi.fn()));
  const first = open();
  await act(async () => {
    expect(await first.result.current.run('upload', send, () => null)).toEqual({ outcome: 'unknown' });
  });
  expect(first.result.current.notice?.text).toMatch(/couldn’t confirm/);
  expect(reload).toHaveBeenCalledOnce();
  first.unmount();
  const next = open();
  expect(next.result.current.locked.get('upload')).toBe(send.mock.calls[0][0]);
  expect(await next.result.current.run('upload', send, () => null)).toEqual({ outcome: 'skipped' });
  expect(send).toHaveBeenCalledOnce();
});

it.each([null, { items: [] }])('retains an accepted operation until its receipt is verified (%j)', async fresh => {
  const send = vi.fn(async (key: string) => ({ key }));
  const open = () => renderHook(() => usePayrollWrites('request', async () => fresh, vi.fn()));
  const first = open();
  await act(async () => {
    expect((await first.result.current.run('ask', send, () => null)).outcome).toBe('pending_verification');
  });
  expect(first.result.current.notice?.kind).toBe('error');
  first.unmount();
  const next = open();
  expect(next.result.current.locked.get('ask')).toBe(send.mock.calls[0][0]);
  expect(await next.result.current.run('ask', send, () => null)).toEqual({ outcome: 'skipped' });
  expect(send).toHaveBeenCalledOnce();
});

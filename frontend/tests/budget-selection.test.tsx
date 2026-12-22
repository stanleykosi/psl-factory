// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { expect, it } from 'vitest';

import { useBudgetFile } from '@/features/finance/accounts-stations/WorkStations';

function csv(name: string) {
  const file = new File([], name);
  let finish!: (text: string) => void;
  let fail!: (error: Error) => void;
  const text = new Promise<string>((resolve, reject) => { finish = resolve; fail = reject; });
  Object.defineProperty(file, 'text', { value: () => text });
  return { file, finish, fail };
}

it.each(['remove', 'replace'])('cannot submit Budget A after %s during its read', async (action) => {
  const { result, unmount } = renderHook(useBudgetFile);
  const a = csv('A.csv');
  const b = csv('B.csv');
  act(() => { void result.current.select(a.file); });
  expect(result.current.currentText()).toBeNull();
  act(() => {
    if (action === 'remove') result.current.remove();
    else void result.current.select(b.file);
  });
  expect(result.current.currentText()).toBeNull();
  if (action === 'replace') await act(async () => { b.finish('B'); });
  await act(async () => { a.finish('A'); });
  expect(result.current.currentText()).toBe(action === 'replace' ? 'B' : null);
  unmount();
});

it('rejects oversized and unreadable CSVs and invalidates a previously enabled press', async () => {
  const { result, unmount } = renderHook(useBudgetFile);
  const a = csv('A.csv');
  const b = csv('B.csv');
  const c = csv('C.csv');
  await act(async () => { void result.current.select(a.file); a.finish('A'); });
  const previous = result.current.currentText;
  expect(previous()).toBe('A');
  await act(async () => { void result.current.select(b.file); b.finish('x'.repeat(100_001)); });
  expect(previous()).toBeNull();
  expect(result.current.selection?.status).toBe('error');
  await act(async () => { void result.current.select(c.file); c.fail(new Error('read failed')); });
  expect(result.current.selection?.status).toBe('error');
  expect(result.current.currentText()).toBeNull();
  unmount();
});

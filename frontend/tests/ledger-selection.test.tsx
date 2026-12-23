// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { expect, it } from 'vitest';
import { useCsv } from '@/features/finance/ledger-stations/LaterStations';

it.each(['csv', 'xlsx'])('only offers the current fully read %s and invalidates old callbacks', async ext => {
  let finish!: () => void;
  const wait = new Promise<void>(resolve => { finish = resolve; });
  const file = (name: string, ready = Promise.resolve()) => Object.assign(new File(['a'], name + '.' + ext), {
    text: async () => { await ready; return name; },
    arrayBuffer: async () => { await ready; return new Uint8Array([65]).buffer; },
  });
  const { result } = renderHook(useCsv);
  let slow!: Promise<void>;
  act(() => { slow = result.current.take(file('old', wait)); });
  expect(result.current.fields()).toBeNull();
  await act(() => result.current.take(file('new')));
  const fields = result.current.fields;
  expect(fields()).toEqual({ filename: 'new.' + ext, [ext]: ext === 'csv' ? 'new' : 'QQ==' });
  await act(async () => { finish(); await slow; });
  expect(result.current.fields()).toEqual(fields());
  await act(() => result.current.take(file('failed', Promise.reject(new Error('failed')))));
  expect(result.current.state?.status).toBe('error');
  expect(result.current.fields()).toBeNull();
  expect(fields()).toBeNull();
  const removing = new Promise<void>(resolve => { finish = resolve; });
  act(() => { slow = result.current.take(file('remove', removing)); result.current.clear(); });
  await act(async () => { finish(); await slow; });
  expect(result.current.fields()).toBeNull();
});

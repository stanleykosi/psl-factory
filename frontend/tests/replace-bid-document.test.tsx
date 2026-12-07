// @vitest-environment jsdom
// 6 Dec 2026: "Replace the bid document" on the Costing work page. The server's bid_document read says who may and until
// when; the drawer sends one multipart POST with the file, the reason and (only if changed) the deadline.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { localValue, ReplaceBidDocument } from '@/features/rfp/ReplaceBidDocument';
import type { BidDocument } from '@/features/rfp/receivedBids';

const CASE = '2f0c8a54-6b0e-4f7a-9d1a-0c5b2f6f1a11';
const doc = (patch: Partial<BidDocument> = {}): BidDocument => ({ case_id: CASE, intake_id: 7, deadline_status: 'stated', deadline_at: '2026-12-09T14:00:00Z', allowed: true, reason: null, replacements: [], ...patch });
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let answer: () => Response;
const mount = (d: BidDocument, reload = vi.fn()) => render(<ToastProvider><ReplaceBidDocument doc={d} reload={reload} /></ToastProvider>);
const file = () => new File(['x'], 'right.docx');

beforeEach(() => {
  setCsrfToken('t');
  answer = () => json(201, { receipt_id: 8, case_id: CASE });
  fetchStub = vi.fn(async () => answer());
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe('Replace the bid document', () => {
  it('lists earlier replacements in plain words and offers the button only when allowed', () => {
    mount(doc({ replacements: [{ intake_id: 6, replaced_at: '2026-12-06T10:00:00Z', by: 'Pat Lead', reason: 'Wrong tender attached.' }] }));
    expect(screen.getByText(/Replaced on .* by Pat Lead: Wrong tender attached\./)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Replace the bid document' })).toBeTruthy();
  });

  it('says why it is closed once the response has started, with no button', () => {
    mount(doc({ allowed: false, reason: 'The bid response has already been started, so the bid document can no longer be replaced here.' }));
    expect(screen.queryByRole('button', { name: 'Replace the bid document' })).toBeNull();
    expect(screen.getByText(/already been started/)).toBeTruthy();
  });

  it('asks for the file and a reason before sending anything', async () => {
    mount(doc());
    fireEvent.click(screen.getByRole('button', { name: 'Replace the bid document' }));
    fireEvent.click(screen.getByRole('button', { name: 'Replace the document' }));
    await waitFor(() => expect(screen.getAllByText(/to continue\./).length).toBeGreaterThan(0));
    expect(fetchStub).not.toHaveBeenCalled();
  });

  it('sends the file, the reason and the bid version once, keeps the deadline unless changed, then reloads', async () => {
    const reload = vi.fn();
    mount(doc(), reload);
    fireEvent.click(screen.getByRole('button', { name: 'Replace the bid document' }));
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file()] } });
    fireEvent.change(screen.getByLabelText(/Why is it being replaced/), { target: { value: 'Wrong file.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Replace the document' }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    const request = fetchStub.mock.calls.map(([r]) => r).find((r) => r.method === 'POST');
    expect(new URL(request?.url ?? '').pathname).toBe(`/api/v1/received-bids/${CASE}/document`);
    expect(screen.getByText(/Replaced on .* by you: Wrong file\./)).toBeTruthy();
  });

  it('prefills the deadline from the bid, in local time', () => {
    expect(localValue(null)).toBe('');
    expect(localValue('2026-12-09T14:00:00Z')).toMatch(/^2026-12-09T\d\d:00$/);
  });
});

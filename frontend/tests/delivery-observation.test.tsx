// @vitest-environment jsdom
// F-93: recording what happened to an uncertain send: the `work.observe` commands and the "Confirm what happened" panel.
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useCallback, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import type { LiveTracking, LiveWorkItem } from '@/api/types';
import { ToastProvider } from '@/components';
import { DeliveryObservationPanel } from '@/features/work-item/live/DeliveryObservationPanel';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';
import { observeCommands } from '@/features/workspace/workItemCommands';
import { sameOriginUrl } from '@/features/workspace/deliveryObservation';

// @ts-expect-error plain ESM module without type declarations
import { observationLive, resetObservationLive } from '../mock/observation-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { resetWorkLive } from '../mock/work-live.mjs';

vi.mock('@/features/workspace/EvidencePicker', () => ({
  // the picker is F-85's; here a button stands for "a PDF was uploaded"
  EvidencePicker: ({ value, onChange }: { value: { name: string } | null; onChange: (f: unknown) => void }) => (
    <button type="button" onClick={() => onChange({ upload_id: 8001, name: 'receipt.pdf', size: 10, sha256: 'a'.repeat(64), download_url: '/x' })}>
      {value ? `Attached ${value.name}` : 'Attach file'}
    </button>
  ),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const read = (path: string, scenario?: string) => (observationLive({ method: 'get', url: new URL(path, 'http://m.local'), scenario, csrfOk: true, persona: 'finance_lead' }) as [number, unknown])[1];
const itemOf = (id: number) => read(`/api/v1/work/${id}`) as LiveWorkItem;
const trackingOf = (id: number) => read(`/api/v1/work/${id}/tracking`) as LiveTracking;

let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const sent = (suffix: string) => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && new URL(r.url).pathname.endsWith(suffix));

beforeEach(() => {
  resetScopedWriteLocks();
  resetWorkLive();
  resetObservationLive();
  scenario = undefined;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const reply = observationLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes }) as [number | string, unknown];
    if (reply[0] === 'drop') throw new TypeError('network down');
    return json(reply[0] as number, reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('observeCommands', () => {
  it('one command per served effect: the served URL, both tokens as loaded, the effect as served, no key', () => {
    const [{ effect, command }] = observeCommands(itemOf(9501), trackingOf(9501));
    expect(effect).toEqual({ job_id: 731, job_type: 'invoice_delivery' });
    expect(command).toMatchObject({ id: 'work.observe.731', label: 'Record and continue', url: '/api/v1/work/9501/delivery-observations', successStatuses: [201], idempotency: { field: null, value: null } });
    const body = command.body({ outcome: 'not_delivered', proof_id: 51, reason: 'Never came.' });
    expect(body).toEqual({ expected_revision: 5, case_revision: 9, outcome: 'not_delivered', effect, proof_id: 51, reason: 'Never came.' });
    // an input cannot replace the effect or a token
    expect(command.body({ effect: { job_id: 1, job_type: 'x' }, expected_revision: 99 })).toMatchObject({ effect, expected_revision: 5 });
  });

  it('one command for each effect, in the served order', () => {
    expect(observeCommands(itemOf(9502), trackingOf(9502)).map((e) => e.command.id)).toEqual(['work.observe.731', 'work.observe.732']);
  });

  it('none when the flag is false, there is no effect, no tracking read yet, or the URL is not this item’s own', () => {
    expect(observeCommands(itemOf(9503), trackingOf(9503))).toEqual([]);
    expect(observeCommands(itemOf(9501), null)).toEqual([]);
    expect(observeCommands(itemOf(9501), { ...trackingOf(9501), uncertain_effects: [] })).toEqual([]);
    expect(observeCommands(itemOf(9506), trackingOf(9506))).toEqual([]);
    expect(observeCommands(itemOf(9501), { ...trackingOf(9501), can_record_delivery_observation: false })).toEqual([]);
  });

  it('refuses every other form of the URL', () => {
    const own = '/api/v1/work/9501/delivery-observations';
    expect(sameOriginUrl(own, own)).toBe(own);
    for (const bad of [null, '', 'https://evil.example/api/v1/work/9501/delivery-observations', '//evil.example/api/v1/work/9501/delivery-observations', '/api/v1/work/9501/../9502/delivery-observations', '/api/v1/work/9501/delivery-observations/', '/api/v1/work/9501/delivery-observations?x=1', '/API/v1/work/9501/delivery-observations', ' /api/v1/work/9501/delivery-observations', '/api/v1/work/9501/%2e%2e/delivery-observations', '/api/v1/work/9502/delivery-observations']) {
      expect(sameOriginUrl(bad, own)).toBeNull();
    }
  });

  it('a null revision or a null case_revision holds the command and stays null in the body (never 0)', () => {
    for (const id of [9504, 9505]) {
      const [{ command }] = observeCommands(itemOf(id), trackingOf(id));
      expect(command.disabledReason).toBe('We don’t have this item’s current version yet. Reload and try again.');
      const body = command.body({});
      expect(body.expected_revision === null || body.case_revision === null).toBe(true);
      expect(body.expected_revision).not.toBe(0);
      expect(body.case_revision).not.toBe(0);
    }
  });
});

/** The panel as the page draws it: the item and tracking are re-read after a write. */
function Page({ id }: { id: number }) {
  const [item, setItem] = useState(() => itemOf(id));
  const [tracking, setTracking] = useState(() => trackingOf(id));
  const reload = useCallback(async () => {
    // the mock keeps what the writes changed, so a read after a write shows the moved revision
    const next = (await (await fetch(new Request(`http://localhost/api/v1/work/${id}`))).json()) as LiveWorkItem;
    setItem(next);
    setTracking(trackingOf(id));
    return next;
  }, [id]);
  return (
    <ToastProvider>
      <p data-testid="revision">{String(item.revision)}</p>
      <DeliveryObservationPanel item={item} tracking={tracking} reload={reload} onAccessLost={() => undefined} />
    </ToastProvider>
  );
}

const button = () => screen.getByRole('button', { name: 'Record and continue' });
const off = () => (button() as HTMLButtonElement).disabled || button().getAttribute('aria-disabled') === 'true';
async function fill(outcome = 'It didn’t arrive.', reason = 'It never came.') {
  fireEvent.click(screen.getByRole('radio', { name: new RegExp(outcome) }));
  fireEvent.change(screen.getByRole('textbox', { name: /Reason/ }), { target: { value: reason } });
  fireEvent.click(screen.getByRole('button', { name: 'Attach file' }));
}
const press = async () => {
  await act(async () => {
    fireEvent.click(button());
  });
};

describe('the panel', () => {
  it('the button stays disabled with the reason beside it until each thing is done', () => {
    render(<Page id={9501} />);
    expect(off()).toBe(true);
    expect(screen.getByText('Choose what happened.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /It arrived/ }));
    expect(screen.getByText('Write a reason.')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: /Reason/ }), { target: { value: 'Seen.' } });
    expect(screen.getByText('Attach proof first.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Attach file' }));
    expect(off()).toBe(false);
    expect(fetchStub).not.toHaveBeenCalled();
  });

  it('refuses a 4001-character reason in the box', () => {
    render(<Page id={9501} />);
    const box = screen.getByRole('textbox', { name: /Reason/ });
    expect(box.getAttribute('maxlength')).toBe('4000');
  });

  it('draws nothing when the flag is false', () => {
    const { container } = render(<Page id={9503} />);
    expect(container.querySelector('section')).toBeNull();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('says it plainly, with no resend, reminder, verification or approval', () => {
    render(<Page id={9501} />);
    const text = document.body.textContent ?? '';
    expect(text).toContain('Your choice is recorded with your name.');
    expect(text.replace('Nothing is resent until a person confirms what happened.', '')).not.toMatch(/resend|remind|verif|approv/i);
    expect(sent('')).toHaveLength(0);
  });

  it('one press sends the proof, then the observation, and tells Recorded from the re-read', async () => {
    render(<Page id={9501} />);
    await fill();
    await press();
    await waitFor(() => expect(screen.getByText(/Recorded: It didn’t arrive/)).toBeTruthy());
    expect(sent('/proofs')).toHaveLength(1);
    expect(sent('/delivery-observations')).toHaveLength(1);
    expect(JSON.parse(await sent('/proofs')[0][0].clone().text())).toEqual({ kind: 'pdf_copy', upload_id: 8001, case_revision: 9 });
    expect(JSON.parse(await sent('/delivery-observations')[0][0].clone().text())).toMatchObject({ expected_revision: 5, case_revision: 9, outcome: 'not_delivered', proof_id: 51 });
    expect(screen.getByTestId('revision').textContent).toBe('6');
  });

  it('after a failed observation a retry sends only the observation, no second proof', async () => {
    render(<Page id={9501} />);
    await fill();
    scenario = 'o422';
    await press();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('A policy value is missing.'));
    scenario = undefined;
    await press();
    await waitFor(() => expect(screen.getByText(/Recorded:/)).toBeTruthy());
    expect(sent('/proofs')).toHaveLength(1);
    expect(sent('/delivery-observations')).toHaveLength(2);
  });

  it('a dropped answer that the list holds is Recorded', async () => {
    render(<Page id={9501} />);
    await fill('It arrived.');
    scenario = 'odrop';
    await press();
    await waitFor(() => expect(screen.getByText(/Recorded: It arrived/)).toBeTruthy());
    expect(sent('/delivery-observations')).toHaveLength(1);
  });

  it('a dropped answer the list does not hold, or a list that fails, locks the button and sends nothing by itself for 60 s', async () => {
    for (const list of [undefined, 'olist']) {
      resetScopedWriteLocks();
      resetObservationLive();
      fetchStub.mockClear();
      const { unmount } = render(<Page id={9501} />);
      await fill();
      scenario = 'odrop0';
      if (list) {
        const original = fetchStub.getMockImplementation()!;
        fetchStub.mockImplementation(async (r) => (r.method === 'GET' && r.url.endsWith('/delivery-observations') ? json(500, { code: 'server_error', message: 'x' }) : original(r)));
      }
      await press();
      await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('We couldn’t confirm that this was recorded. Check the page before trying again.'));
      expect(off()).toBe(true);
      const posts = sent('/delivery-observations').length;
      vi.useFakeTimers();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_000);
      });
      vi.useRealTimers();
      expect(sent('/delivery-observations')).toHaveLength(posts);
      expect(off()).toBe(true);
      unmount();
    }
  });

  it('a dropped proof answer reads the proofs list before any second proof is sent', async () => {
    render(<Page id={9501} />);
    await fill();
    scenario = 'pdrop';
    await press();
    // the list holds the proof, so the observation goes on with its id and no second proof is sent
    await waitFor(() => expect(screen.getByText(/Recorded:/)).toBeTruthy());
    expect(sent('/proofs')).toHaveLength(1);
  });

  it('a dropped proof the list does not hold says so and sends no observation; a failing list locks', async () => {
    render(<Page id={9501} />);
    await fill();
    scenario = 'pdrop0';
    await press();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('The proof was not attached.'));
    expect(sent('/delivery-observations')).toHaveLength(0);
    scenario = 'pdrop0';
    const original = fetchStub.getMockImplementation()!;
    fetchStub.mockImplementation(async (r) => (r.method === 'GET' && r.url.endsWith('/proofs') ? json(500, { code: 'server_error', message: 'x' }) : original(r)));
    await press();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('We couldn’t confirm that the proof was attached.'));
    expect(off()).toBe(true);
    expect(sent('/proofs')).toHaveLength(2);
    expect(sent('/delivery-observations')).toHaveLength(0);
  });

  it('a 403 with csrf_failed refreshes the session once, says to press again and sends nothing more', async () => {
    render(<Page id={9501} />);
    await fill();
    scenario = 'o403csrf';
    await press();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Press the button again.'));
    vi.useFakeTimers();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(sent('/delivery-observations')).toHaveLength(1);
    expect(fetchStub.mock.calls.filter(([r]) => new URL(r.url).pathname === '/api/v1/session')).toHaveLength(1);
  });

  it('a double press sends one request', async () => {
    render(<Page id={9501} />);
    await fill();
    await act(async () => {
      fireEvent.click(button());
      fireEvent.click(button());
    });
    await waitFor(() => expect(screen.getByText(/Recorded:/)).toBeTruthy());
    expect(sent('/proofs')).toHaveLength(1);
    expect(sent('/delivery-observations')).toHaveLength(1);
  });

  it('draws one panel per effect and never the job id', () => {
    render(<Page id={9502} />);
    expect(screen.getAllByRole('heading', { name: 'Confirm what happened' })).toHaveLength(2);
    expect(document.body.textContent).not.toMatch(/73[12]/);
    expect(within(document.body).getAllByText('Invoice delivery')).toHaveLength(2);
  });

  it('holds the button with the version reason when a token is missing', () => {
    render(<Page id={9504} />);
    fireEvent.click(screen.getByRole('radio', { name: /It arrived/ }));
    fireEvent.change(screen.getByRole('textbox', { name: /Reason/ }), { target: { value: 'Seen.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Attach file' }));
    expect(off()).toBe(true);
    expect(screen.getByText('We don’t have this item’s current version yet. Reload and try again.')).toBeTruthy();
  });
});

// @vitest-environment jsdom
// L08 Minutes on the station boards (10 Dec 2026): The meeting, Decisions & actions, Draft minutes, PMO Lead review, Send. The fetch stand-in is
// the minutes mock itself (mock/minutes-live.mjs). 5601 is the PM at Decisions & actions, 5602 Tola is reading, 5603 the draft waits to be sent
// for review, 5604 the PMO Lead's turn, 5605 approved and the PM records the send, 5607 internal minutes.
import { readFileSync } from 'node:fs';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { stationOf, type Readback } from '@/features/minutes/minutesModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { MINUTES_PATH, minutesLive, resetMinutesLive } from '../mock/minutes-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/5601', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Camala Chelsea', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const bodies = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as { minutes: { client_attendee_keys: string[]; actions: { due_at: string; client_owner?: string }[] }; verdict?: string; note?: string; sent_to?: string; how?: string; kind?: string } })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetMinutesLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!MINUTES_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = minutesLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'pm', rawBytes }) as [number, unknown];
    return json(status, body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (id: number, wait: RegExp | string) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Minutes stations in order/ });
const station = (n: number, name: RegExp) => fireEvent.click(within(bar()).getByRole('button', { name: new RegExp(`^0${n}.*${name.source}`) }));
const readback = (id: number) => (minutesLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/minutes`), scenario: undefined, csrfOk: true, persona: 'pm' }) as [number, Readback])[1];

describe('five stations', () => {
  it('the bar names the five and the PM’s turn is Decisions & actions', async () => {
    await open(5601, 'Tola’s suggestions · change anything');
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(5);
    for (const name of ['The meeting', 'Decisions & actions', 'Draft minutes', 'PMO Lead review', 'Send']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(stationOf(readback(5601))).toBe('actions');
    expect(stationOf(readback(5602))).toBe('actions');
  });

  it('confirming sends the kept rows only, with the client attendee marked from the contacts, and nothing is said as done before the re-read', async () => {
    await open(5601, 'Tola’s suggestions · change anything');
    // the owner choices come from the project's people and its client contacts
    await waitFor(() => expect(screen.getAllByRole('option', { name: 'Emeka Obi (client)' }).length).toBeGreaterThan(0));
    fireEvent.click(screen.getByRole('button', { name: 'Remove action 6' }));
    fireEvent.change(screen.getByLabelText('Due date of action 1'), { target: { value: '2026-12-12' } });
    expect(screen.getByText('Changed · was Fri 11 Dec')).toBeTruthy();
    station(1, /The meeting/);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Adaora Nwosu, client' }));
    expect(writes()).toHaveLength(0);
    station(2, /Decisions & actions/);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm decisions and actions' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [{ path, body }] = await bodies();
    expect(path).toBe('/api/v1/work/5601/minutes/confirmation');
    expect(body.minutes.client_attendee_keys).toEqual(['person:1b2c3d00-0000-4000-8000-000000000001']);
    expect(body.minutes.actions).toHaveLength(5);
    expect(body.minutes.actions[0].due_at).toContain('2026-12-12');
    expect(body.minutes.actions.find((a: { client_owner?: string }) => a.client_owner === 'Emeka Obi')).toBeTruthy();
    await screen.findAllByText(/Tola is drafting the minutes/);
  });

  it('while Tola is reading, the meeting station says so, and the PM can still open the next one', async () => {
    await open(5602, 'TOLA IS READING');
    expect(screen.getByText('In progress')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Who was there' })).toBeTruthy();
    station(2, /Decisions & actions/);
    expect(screen.getByRole('button', { name: 'Add a decision' })).toBeTruthy();
  });

  it('the draft is read only and the PM sends it for review', async () => {
    await open(5603, /Tola’s draft minutes · read only/);
    expect(screen.queryByRole('textbox', { name: 'Decisions' })).toBeNull();
    expect(screen.getByText(/Changing the draft’s wording here is PSL to confirm/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Send for review' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await bodies())[0].path).toBe('/api/v1/work/5603/minutes/review-request');
  });

  it('the review has Download PDF at the top of the right panel, and return needs a reason', async () => {
    await open(5604, /Read only · the minutes as they will read/);
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getByRole('button', { name: 'Download PDF' })).toBeTruthy();
    expect(receipt.querySelector('.sl-label + button')?.textContent).toBe('Download PDF');
    expect(document.querySelector('.mn-doc')?.textContent).toContain('Minutes: MTG-004');
    const printed = vi.fn();
    vi.stubGlobal('print', printed);
    fireEvent.click(within(receipt).getByRole('button', { name: 'Download PDF' }));
    expect(printed).toHaveBeenCalled();
    expect((within(receipt).getByRole('button', { name: 'Return' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(receipt).getByLabelText('Reason, needed only if you return it'), { target: { value: 'Add the budget.' } });
    fireEvent.click(within(receipt).getByRole('button', { name: 'Return' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ kind: 'document', verdict: 'return', note: 'Add the budget.' });
  });

  it('send: who gets it and the message are PSL to confirm, and the PM records the send', async () => {
    await open(5605, /Send the minutes · check who gets them/);
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThanOrEqual(3);
    expect(screen.getByText('Owns an action; not at the meeting')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Who it was sent to'), { target: { value: 'Adaora Nwosu' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record that it was sent' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await bodies())[0].body).toMatchObject({ sent_to: 'Adaora Nwosu', how: 'email' });
  });

  it('send: a copy filed for PSL staff is not called sent to the client, and an empty attendance reads "attendance not recorded"', async () => {
    await open(5609, /Filed in the project records · send them to the client/);
    expect(screen.getByText('Filed in the project records; not sent to the client')).toBeTruthy();
    expect(screen.getByText(/It is not a send to the client/)).toBeTruthy();
    expect(screen.getAllByText('Owns an action; attendance not recorded').length).toBeGreaterThan(0);
    expect(screen.queryByText(/not at the meeting/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Record that it was sent' })).toBeTruthy();
  });

  it('internal minutes skip the review and the send, and say so', async () => {
    await open(5607, /Internal minutes are not sent/);
    expect(within(bar()).getAllByText('Skipped')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /Record that it was sent|Approve/ })).toBeNull();
  });
});

describe('row rules', () => {
  it('a row is its field, Why? and × last; no source chips, no Keep/Edit buttons; the Changed tag floats; removed rows can be put back', async () => {
    await open(5601, 'Tola’s suggestions · change anything');
    const field = screen.getByLabelText('Decision 1');
    const row = field.closest('.st-row') as HTMLElement;
    expect(row.lastElementChild?.getAttribute('aria-label')).toBe('Remove decision 1');
    expect(row.children[row.children.length - 2].textContent).toBe('Why?');
    expect(screen.queryByRole('button', { name: /^(Keep|Edit)\b/ })).toBeNull();
    expect(row.querySelector('.sl-source__chip')).toBeNull();
    fireEvent.change(field, { target: { value: 'The pilot moves to May.' } });
    expect(within(row).getByText(/^Changed · was/).className).toBe('st-was');
    fireEvent.click(within(row).getByRole('button', { name: 'Remove decision 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Put back' }));
    expect(within(screen.getByLabelText('Receipt')).getByText('Decisions kept').nextSibling?.textContent).toBe('3');
  });

  it('the summary is sticky and as tall as its content; tags and chips are only as wide as their words', () => {
    const layout = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    const rule = /\.sl-receipt \{[^}]*\}/.exec(layout)?.[0] ?? '';
    expect(rule).toMatch(/position: sticky/);
    expect(rule).toMatch(/align-self: start/);
    const css = readFileSync('src/features/minutes/minutes.css', 'utf8');
    expect(/\.mn-side \{[^}]*\}/.exec(css)?.[0]).toMatch(/inline-flex/);
    expect(/\.mn-person \{[^}]*\}/.exec(css)?.[0]).toMatch(/inline-flex/);
  });
});

describe('phone', () => {
  it('draws the compact station bar, taps of 44px and the receipt’s action in the sticky bar', async () => {
    phoneWidth();
    await open(5601, /Tola’s suggestions/);
    expect(document.querySelector('.st-phonebar')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Your action' })).toBeTruthy();
    const css = readFileSync('src/features/minutes/minutes.css', 'utf8');
    expect(css).toMatch(/\.mn-select \{ height: 44px/);
    expect(css).toMatch(/\.mn-person \{ min-height: 44px/);
    expect(css).toMatch(/\.mn-download \{ width: 100%; min-height: 44px/);
  });
});

describe('the mock is the contract', () => {
  it('every read matches the live schema', () => {
    const spec = JSON.parse(readFileSync('../contracts/psl-factory.openapi.json', 'utf8'));
    const props = spec.paths['/api/v1/work/{work_id}/minutes'].get.responses['200'].content['application/json'].schema.properties;
    for (const id of [5601, 5602, 5603, 5604, 5605, 5606, 5607, 5608, 5609]) {
      const body = readback(id) as unknown as Record<string, unknown>;
      expect(Object.keys(props).filter((k) => !(k in body)), String(id)).toEqual([]);
    }
  });
});

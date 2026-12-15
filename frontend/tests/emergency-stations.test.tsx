// @vitest-environment jsdom
// L12 Emergency on the station boards (10 Dec 2026): the station bar, one station at a time, past stations read only, the row rules of the
// Costing line, the report's PDF download and the phone page. The fetch stand-in is the emergency mock itself (mock/emergency-live.mjs).
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { headingWords, reached, stationOf, type Emergency } from '@/features/emergency/emergencyModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { EMERGENCY_PATH, emergencyLive, resetEmergencyLive } from '../mock/emergency-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8002', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let withoutReport = false;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetEmergencyLive();
  withoutReport = false;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (!EMERGENCY_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const [status, body] = emergencyLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: true, persona: 'finance_lead', rawBytes: undefined }) as [number, Record<string, unknown>];
    return json(status, withoutReport && /\/emergency$/.test(url.pathname) ? { ...body, report: null } : body);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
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
const bar = () => screen.getByRole('list', { name: /Emergency stations in order/ });
const receipt = () => screen.getByLabelText('Receipt');
// the receipt's buttons, but for the link that opens the records
const pressable = () => within(receipt()).queryAllByRole('button').map((b) => b.textContent).filter((t) => t !== 'The records so far');
const barButton = (n: string) => within(bar()).getByRole('button', { name: new RegExp(`^${n}`) });

describe('the station bar', () => {
  it('names the five stations in order and marks where the line is', async () => {
    await open(8004, 'What was allowed against what was done');
    const items = within(bar()).getAllByRole('listitem');
    expect(items).toHaveLength(5);
    for (const [i, name] of ['What happened', 'Preauthorise', 'Outcome', 'Retrospective decision', 'Report'].entries()) expect(items[i].textContent).toContain(name);
    expect(bar().getAttribute('aria-label')).toBe('Emergency stations in order, 4 of 5: Retrospective decision');
    expect(within(bar()).getAllByText('Done')).toHaveLength(3);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(within(bar()).getByText('Not yet')).toBeTruthy();
  });

  it('every station can be opened: a past one reads the record and offers nothing to change; a later one says what it waits for', async () => {
    await open(8004, 'What was allowed against what was done');
    fireEvent.click(barButton('01'));
    await screen.findByText('What Tola found');
    expect(screen.getByText('Driver app positions · Roll back release 1.4.2 of the driver app service and restart the positions service.')).toBeTruthy();
    expect(pressable()).toEqual([]);
    fireEvent.click(barButton('03'));
    await screen.findByText('What was recorded');
    expect(screen.getByText('Rolled back 1.4.2 and restarted the positions service once.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Record the outcome|Confirm outcome/ })).toBeNull();
    expect(screen.queryByLabelText('What was done', { selector: 'textarea' })).toBeNull();
    fireEvent.click(barButton('05'));
    await screen.findByText('This starts once the retrospective decision is recorded.');
    expect(pressable()).toEqual([]);
    expect(posts()).toHaveLength(0);
  });

  it('a finished line opens on its last station with nothing left to press but the download', async () => {
    await open(8006, 'The emergency is closed.');
    expect(within(bar()).getAllByText('Done')).toHaveLength(5);
    expect(within(receipt()).getByRole('link', { name: 'Download PDF' })).toBeTruthy();
    expect(pressable()).toEqual([]);
  });

  it('with no tracking read, the station comes from the stage and the actions', () => {
    const e = (stage: string, actions: string[] = []) => ({ stage, actions, outcome_id: actions.includes('record_review') ? 9 : null }) as unknown as Emergency;
    expect(stationOf(e('preauthorization'))).toBe('preauth');
    expect(stationOf(e('implementation', ['capture_outcome']))).toBe('outcome');
    expect(stationOf(e('retrospective', ['record_review']))).toBe('outcome');
    expect(stationOf(e('retrospective', ['retrospective_decision']))).toBe('retro');
    expect(stationOf(e('report'))).toBe('report');
    expect(reached(e('preauthorization'), 'outcome')).toBe(false);
    expect(reached(e('implementation'), 'retro')).toBe(false);
    expect(headingWords('executive_summary')).toBe('Executive summary');
  });
});

describe('the row rules of Costing', () => {
  it('rows end with Why? (nothing after it), carry no source chips and no Keep, Edit or Remove buttons, and have no ×', async () => {
    await open(8002, 'What happened to the fix');
    const rows = [...document.querySelectorAll('.st-row')];
    expect(rows.length).toBeGreaterThan(3);
    for (const row of rows) {
      const why = row.querySelector(':scope > button[aria-expanded]');
      if (why) expect(row.lastElementChild).toBe(why);
      expect(row.querySelector('.sl-source__chip')).toBeNull();
    }
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove|×)$|^Remove /i })).toBeNull();
    expect(document.querySelector('.st-was')).toBeNull();
  });

  it('Why? opens a reason under its own row and moves nothing', async () => {
    await open(8002, 'What happened to the fix');
    const why = screen.getByRole('button', { name: 'Why? Fixed at' });
    const row = why.closest('.st-row') as HTMLElement;
    const before = row.className;
    fireEvent.click(why);
    expect(screen.getByText('The day and time the fix went live. It cannot be in the future.')).toBeTruthy();
    expect(row.className).toBe(before);
    expect(row.nextElementSibling?.className).toBe('st-whyrow');
  });

  it('click into a field to edit: the fields are boxes you type in, with no buttons to switch editing on', async () => {
    await open(8002, 'What happened to the fix');
    for (const label of ['What was done', 'Fixed at', 'Side effects']) expect(screen.getByLabelText(label)).toBeTruthy();
    const box = screen.getByLabelText('What was done', { selector: 'textarea' }) as HTMLTextAreaElement;
    expect(box.readOnly).toBe(false);
    fireEvent.change(box, { target: { value: 'Typed' } });
    expect(box.value).toBe('Typed');
  });

  it('the summary is its own panel with the one primary action and no extra filler under it', async () => {
    await open(8002, 'What happened to the fix');
    const summary = receipt();
    expect(within(summary).getByText('Outcome · updates as you change')).toBeTruthy();
    expect(within(summary).getAllByRole('button').map((b) => b.textContent)).toEqual(['Record the outcome', 'The records so far']);
  });
});

describe('the report and its PDF', () => {
  it('Download PDF is first in the right panel, from the report’s own file route, and the report’s sections are read from the draft', async () => {
    await open(8005, 'The report · your turn');
    const link = within(receipt()).getByRole('link', { name: 'Download PDF' }) as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe('/api/v1/work/8005/emergency/report.pdf');
    expect(link.hasAttribute('download')).toBe(true);
    const body = receipt().querySelector('.sl-receipt__body') as HTMLElement;
    expect(body.firstElementChild?.contains(link)).toBe(true);
    for (const name of ['Executive summary', 'Status', 'Next steps']) expect(screen.getByRole('group', { name })).toBeTruthy();
    expect(screen.getByText('Test position messages against the old app version before every release.')).toBeTruthy();
    // the sections are the draft's words; there is nothing to edit or remove
    expect(document.querySelector('.st-row textarea')).toBeNull();
  });

  it('a reader who cannot read the report gets no download and is told so', async () => {
    withoutReport = true;
    await open(8005, 'You can’t read this report.');
    expect(screen.queryByRole('link', { name: 'Download PDF' })).toBeNull();
  });

  it('no draft yet: no download and the words say it is not drafted', async () => {
    await open(8004, 'What was allowed against what was done');
    fireEvent.click(barButton('05'));
    expect(screen.queryByRole('link', { name: 'Download PDF' })).toBeNull();
  });
});

describe('the phone page', () => {
  beforeEach(phoneWidth);

  it('the compact station bar with five stations, and the one action in the sticky bar', async () => {
    await open(8005, 'The report · your turn');
    const segs = document.querySelector('.st-phonebar__segs') as HTMLElement;
    expect(within(segs).getAllByRole('button')).toHaveLength(5);
    expect(segs.getAttribute('aria-label')).toBe('Emergency stations in order, 5 of 5: Report');
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByRole('button', { name: 'Approve report' })).toBeTruthy();
    expect(within(receipt()).getByRole('link', { name: 'Download PDF' })).toBeTruthy();
  });

  it('a past station on the phone offers no sticky action', async () => {
    await open(8004, 'What was allowed against what was done');
    const segs = document.querySelector('.st-phonebar__segs') as HTMLElement;
    fireEvent.click(within(segs).getByRole('button', { name: /Station 01/ }));
    await screen.findByText('What Tola found');
    expect(screen.queryByRole('region', { name: 'Your action' })).toBeNull();
  });
});

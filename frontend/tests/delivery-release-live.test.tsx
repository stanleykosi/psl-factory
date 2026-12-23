// @vitest-environment jsdom
// F-113B: the release gates page on the live work item against the live-shaped mock (mock/delivery-release.mjs): the three writes and
// each safety rule: one request per press, no automatic retry, a lost answer locks, the result from the re-read, no client rule on who decides.
// 10 Dec 2026 (L13 boards): the page is three stations (Progress, Readiness decision, Record the release); 4801 to 4803 and 4812 to 4814 are on the decision,
// 4804 to 4807 on Progress, 4808 to 4810 on the release and 4811 is recorded.
import { readFileSync } from 'node:fs';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';
import { setWhen } from './controls';

// @ts-expect-error plain ESM module without type declarations
import { RELEASE_PATH, releaseLive, resetReleaseLive } from '../mock/delivery-release.mjs';
// @ts-expect-error plain ESM module without type declarations
import { CASE_FILES_PATH } from '../mock/work-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4801', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const calls = () => fetchStub.mock.calls.map(([r]) => ({ method: r.method, path: new URL(r.url).pathname }));
const posts = (path?: RegExp) => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && (!path || path.test(new URL(r.url).pathname)));
const writes = () => posts(/\/work\/\d+\/(planning-exit|release-register)$/);
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
let gate: Promise<void> | null = null;

beforeEach(() => {
  resetScopedWriteLocks();
  resetReleaseLive();
  scenario = undefined;
  gate = null;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    // the case file upload is multipart: its bytes are not read here
    if (CASE_FILES_PATH.test(url.pathname)) return json(200, { upload_id: 8001, name: 'release.pdf', size: 16, sha256: 'a'.repeat(64), download_url: '/x' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const args = { method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes };
    if (!RELEASE_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    const reply = releaseLive(args) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string = 'Checks still open') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
  await screen.findAllByLabelText('Receipt');
};
const bar = () => screen.getByRole('list', { name: /Release readiness stations in order/ });
const station = (n: number, name: RegExp) => fireEvent.click(within(bar()).getByRole('button', { name: new RegExp(`^0${n}.*${name.source}`) }));
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const press = (name: string | RegExp) => fireEvent.click(button(name));
const uploaded = () => waitFor(() => expect(document.querySelector('.psl-reason')?.textContent ?? '').not.toMatch(/Upload the release record/));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

describe('three stations: Progress, Readiness decision, Record the release', () => {
  it('the bar names the three; the reader’s turn is the decision, and each station draws its own page', async () => {
    await open(4801);
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(3);
    for (const name of ['Progress', 'Readiness decision', 'Record the release']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(within(bar()).getByText('Done')).toBeTruthy();
    expect(within(bar()).getByText('Not yet')).toBeTruthy();
    // opening reads only
    expect(calls().filter((c) => c.method !== 'GET')).toEqual([]);
    expect(calls().some((c) => c.path.includes('decision-appointments'))).toBe(false);
    station(3, /Record the release/);
    expect(screen.getByText('Waiting for the release readiness record to be prepared.')).toBeTruthy();
    station(1, /Progress/);
    expect(screen.getByText(/Tola’s readiness check/)).toBeTruthy();
  });

  it('Progress reads each check from the records: Ready only when the records are current, the owner beside it, nothing to press', async () => {
    await open(4801);
    station(1, /Progress/);
    // the Planning and Execution checks only: the project's other phases are not this line's readiness
    expect(screen.getAllByText('Planning').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Initiation').every((el) => el.closest('[hidden]') !== null)).toBe(true);
    expect(screen.getAllByText('Closure checklist').every((el) => el.closest('[hidden]') !== null)).toBe(true);
    const status = screen.getByRole('radiogroup', { name: 'Planning exit decided, status' });
    expect(within(status).getByRole('radio', { name: 'Missing' }).getAttribute('aria-checked')).toBe('true');
    expect(within(status).getByRole('radio', { name: 'Ready' }).getAttribute('aria-checked')).toBe('false');
    // Ready and Missing are read only: the other choice is off, and setting one by hand reads PSL to confirm
    expect(within(status).getByRole('radio', { name: 'Ready' }).getAttribute('aria-disabled')).toBe('true');
    expect(screen.getByText(/Setting a check by hand: PSL to confirm\./)).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Planning sources current, what Tola found' }).textContent).toBe('The record on file is not for the current scope');
    expect(screen.getByRole('group', { name: 'Issue register reviewed, what Tola found' }).textContent).toBe('Not checked yet');
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getByText('Checks ready').nextSibling?.textContent).toBe('0 of 4');
    expect(within(receipt).getByText('Still missing').nextSibling?.textContent).toBe('4');
    expect(within(receipt).getByText('Who still owes evidence')).toBeTruthy();
    expect(within(receipt).getByText('Engineering')).toBeTruthy();
    expect(within(receipt).queryByRole('button', { name: /Ready to release|Return|Record the release|Prepare/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('past stations read the record and change nothing', async () => {
    await open(4811, /Release recorded/);
    expect(within(bar()).getAllByText('Done')).toHaveLength(3);
    station(2, /Readiness decision/);
    expect(screen.getAllByText(/Approved by PMO Lead/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /^(Ready to release|Return)$/ })).toBeNull();
    station(1, /Progress/);
    expect(screen.queryByRole('button', { name: /^(Ready to release|Return|Record the release)$/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });
});

describe('the Costing row rules', () => {
  it('a check row is its name, the field, Why? and nothing after it: no source chip, no ×, no Keep, Edit or Remove', async () => {
    await open(4801);
    station(1, /Progress/);
    const row = screen.getByRole('radiogroup', { name: 'Planning exit decided, status' }).closest('.st-row') as HTMLElement;
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(row.querySelector('.sl-source__chip, .sl-source')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)\b/ })).toBeNull();
    expect(within(row).queryByRole('button', { name: /^Remove/ })).toBeNull();
    fireEvent.click(within(row).getByRole('button', { name: 'Why? Planning exit decided' }));
    expect(screen.getByText(/so Tola marks it Missing until there is\./)).toBeTruthy();
  });

  it('click into a field to edit it on the release record, and nothing shifts', async () => {
    await open(4810, 'The release record');
    const field = screen.getByRole('textbox', { name: 'Release name' }) as HTMLInputElement;
    const row = field.closest('.st-row') as HTMLElement;
    const before = [...row.children].map((c) => c.tagName + c.className);
    fireEvent.change(field, { target: { value: 'REL-2026-045' } });
    expect(field.value).toBe('REL-2026-045');
    expect([...row.children].map((c) => c.tagName + c.className)).toEqual(before);
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)\b/ })).toBeNull();
  });

  it('the stylesheets keep the summary sticky and only as tall as its content, tags and toggles only as wide as their words, and room above the confirm bar', () => {
    const layout = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    const rule = /\.sl-receipt \{[^}]*\}/.exec(layout)?.[0] ?? '';
    expect(rule).toMatch(/position: sticky/);
    expect(rule).toMatch(/align-self: start/);
    expect(rule).not.toMatch(/(?<![-\w])height: (100%|\d)/);
    expect(layout).toMatch(/\.sl-sticky/);
    expect(layout).toMatch(/padding-bottom/);
    const css = readFileSync('src/features/stations/stations.css', 'utf8');
    expect(/\.st-was \{[^}]*\}/.exec(css)?.[0]).toMatch(/position: absolute/);
    expect(/\.st-note \{[^}]*\}/.exec(css)?.[0]).toMatch(/flex: none/);
    expect(/\.st-choices \{[^}]*\}/.exec(css)?.[0]).toMatch(/inline-flex/);
    expect(/\.st-owner \{[^}]*\}/.exec(readFileSync('src/features/delivery-release/release.css', 'utf8'))?.[0]).toMatch(/flex: none/);
  });
});

describe('on a phone', () => {
  it('the station bar is the phone’s own, the checks wrap onto their own lines and the decision sits in the sticky bar', async () => {
    phoneWidth();
    await open(4801);
    const phoneBar = screen.getByRole('region', { name: 'Stations' });
    expect(within(phoneBar).getByText('2 of 3')).toBeTruthy();
    expect(within(phoneBar).getAllByRole('button', { name: /^Station 0\d,/ })).toHaveLength(3);
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getByRole('button', { name: 'Ready to release' })).toBeTruthy();
    expect(within(sticky).getByRole('button', { name: 'Return' })).toBeTruthy();
    fireEvent.click(within(phoneBar).getByRole('button', { name: /^Station 01,/ }));
    expect(screen.getByRole('radiogroup', { name: 'Planning exit decided, status' })).toBeTruthy();
    expect(readFileSync('src/features/delivery-release/release.css', 'utf8')).toMatch(/@media \(max-width: 719\.98px\)[^]*\.st-owner/);
    // every tap target is at least 44 high on a phone
    expect(readFileSync('src/features/stations/stations.css', 'utf8')).toMatch(/\.st-row \.psl-btn \{ min-width: 44px; min-height: 44px/);
  });
});

describe('reading', () => {
  it('4807 asks for the appointments, says the release is on hold, and draws no decision form (AC16)', async () => {
    await open(4807, 'Progress');
    station(2, /Readiness decision/);
    expect(calls().some((c) => c.path.includes('decision-appointments'))).toBe(true);
    expect((await screen.findByRole('link', { name: 'Open Setup roles' })).getAttribute('href')).toBe('/setup/roles');
    expect(screen.getAllByText('This release is on hold until a PMO Lead is assigned.').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Ready to release|Return/ })).toBeNull();
  });
  it('the records sit behind the Reference link: the phases, the planning decision and the client testing', async () => {
    await open(4801);
    fireEvent.click(screen.getAllByRole('button', { name: 'The release records' })[0]);
    const drawer = screen.getByRole('complementary', { name: 'Reference' });
    for (const phase of ['Initiation', 'Planning', 'Execution', 'Closure']) expect(within(drawer).getAllByText(phase).length).toBeGreaterThan(0);
    expect(within(drawer).getAllByText('CURRENT').length).toBeGreaterThan(0);
    expect(within(drawer).getByText('BRAND NEW STATUS')).toBeTruthy();
    expect(within(drawer).queryByText(/0 records/)).toBeNull();
    expect(within(drawer).getByText('Proof is out of date')).toBeTruthy();
  });
  it('a failing client-testing read hides only that row (AC22)', async () => {
    scenario = 'uat500';
    await open(4801);
    fireEvent.click(screen.getAllByRole('button', { name: 'The release records' })[0]);
    const drawer = screen.getByRole('complementary', { name: 'Reference' });
    expect(within(drawer).queryByText('Client testing')).toBeNull();
    expect(within(drawer).getAllByText('Planning decision').length).toBeGreaterThan(0);
  });
  it('the wrong record reads "This record is unavailable." (AC25)', async () => {
    render(<ToastProvider><LiveWorkItemView id="4890" tab="overview" /></ToastProvider>);
    expect((await screen.findAllByText('This record is unavailable.')).length).toBeGreaterThan(0);
  });
});

describe('who sees which controls (AC5, AC6, AC10, AC11, AC24)', () => {
  it('4801 shows Ready to release and Return, no Reject, an optional evidence select with nothing chosen', async () => {
    await open(4801);
    expect(button('Ready to release').disabled).toBe(false);
    expect(button('Return').disabled).toBe(true);
    expect(screen.queryByRole('button', { name: /Reject/ })).toBeNull();
    expect(screen.getByRole('combobox', { name: /Evidence \(optional\)/ }).textContent).toMatch(/Choose evidence/);
    expect(screen.getByText('You can approve this yourself.')).toBeTruthy();
  });
  it('checks that are open say so, and the release rule is PSL’s to confirm', async () => {
    await open(4801);
    expect(screen.getByText(/4 checks are open\. PSL to confirm whether a release may go with checks missing\./)).toBeTruthy();
    expect(screen.getAllByText(/PSL has not set a rule for releasing with items missing/).length).toBeGreaterThan(0);
  });
  it('4802 (no proofs, cannot approve directly): both buttons off with the reason, and a press sends nothing', async () => {
    await open(4802);
    expect(screen.getAllByText('No evidence is on file for this decision yet.').length).toBeGreaterThan(0);
    expect(button('Ready to release').disabled).toBe(true);
    expect(button('Return').disabled).toBe(true);
    press('Ready to release');
    press('Return');
    expect(writes()).toHaveLength(0);
    expect(screen.queryByText('You can approve this yourself.')).toBeNull();
  });
  it('4813 (no proofs, direct): Ready to release is on, Return is off', async () => {
    await open(4813);
    expect(button('Ready to release').disabled).toBe(false);
    expect(button('Return').disabled).toBe(true);
  });
  it('4803 (packet null): the form is off with its reason and nothing is sent', async () => {
    await open(4803);
    expect(screen.getAllByText('Waiting for the packet').length).toBeGreaterThan(0);
    expect(button('Ready to release').disabled).toBe(true);
    expect(screen.getAllByText('This can’t be decided yet.').length).toBeGreaterThan(0);
    press('Ready to release');
    expect(writes()).toHaveLength(0);
  });
  it('4812 (the item\'s version unknown): nothing is sent', async () => {
    await open(4812);
    expect(button('Ready to release').disabled).toBe(true);
    press('Ready to release');
    expect(writes()).toHaveLength(0);
  });
  it('4804 (cannot decide): no form, no buttons, "Waiting for the PMO Lead"', async () => {
    await open(4804, 'Progress');
    station(2, /Readiness decision/);
    expect(screen.getAllByText('Waiting for the PMO Lead to decide.').length).toBeGreaterThan(0);
    expect(within(screen.getByLabelText('Receipt')).queryByRole('button', { name: /Ready to release|Return|Prepare|Record the release/ })).toBeNull();
    expect(screen.queryByLabelText('Decide the release readiness')).toBeNull();
  });
});

describe('deciding the release readiness (AC7, AC8, AC12)', () => {
  it('a direct approval sends one request with the loaded tokens and packet, no evidence_id, and the result comes from the re-read', async () => {
    await open(4801);
    press('Ready to release');
    await screen.findAllByText(/Approved by PMO Lead, Kemi Adebayo/);
    expect(await sent()).toEqual([{ path: '/api/v1/work/4801/planning-exit', body: { verdict: 'approve', packet: 'a'.repeat(64), expected_revision: 6, case_revision: 41 } }]);
    expect(screen.getAllByText(/approved directly/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Ready to release' })).toBeNull();
    // the GETs after the press are the re-read
    expect(calls().filter((c) => c.method === 'GET' && c.path.endsWith('/planning-exit')).length).toBeGreaterThan(1);
  });
  it('a chosen proof and a written reason go with the approval', async () => {
    await open(4801);
    type('Reason, needed only if you return it', 'Looks complete');
    choose(/Evidence/, /signed pdf · version 1/);
    press('Ready to release');
    await screen.findAllByText(/Approved by PMO Lead/);
    expect((await sent())[0].body).toMatchObject({ verdict: 'approve', note: 'Looks complete', evidence_id: 61 });
  });
  it('a person who cannot approve directly sends only with a chosen proof (4814)', async () => {
    await open(4814);
    expect(button('Ready to release').disabled).toBe(true);
    expect(screen.queryByText('You can approve this yourself.')).toBeNull();
    choose(/Evidence for this decision/, /signed pdf/);
    expect(button('Ready to release').disabled).toBe(false);
    press('Ready to release');
    await screen.findAllByText(/Approved by PMO Lead/);
    expect((await sent())[0].body).toMatchObject({ verdict: 'approve', evidence_id: 61 });
    expect(screen.getAllByText(/Approved by PMO Lead, Kemi Adebayo, .*/)[0].textContent).not.toMatch(/directly/);
  });
  it('Return needs a reason and a proof; with both it sends them and the related issue (AC8)', async () => {
    await open(4801);
    type('Reason, needed only if you return it', 'Missing the test plan');
    expect(button('Return').disabled).toBe(true);
    choose(/Evidence/, /signed pdf/);
    choose(/Related issue/, /ISS-0301/);
    expect(button('Return').disabled).toBe(false);
    press('Return');
    await screen.findAllByText(/Kemi Adebayo returned the release/);
    expect((await sent())[0].body).toEqual({ verdict: 'return', note: 'Missing the test plan', evidence_id: 61, issue_id: 301, packet: 'a'.repeat(64), expected_revision: 6, case_revision: 41 });
  });
  it('a return without a related issue has no issue_id', async () => {
    await open(4801);
    type('Reason, needed only if you return it', 'No');
    choose(/Evidence/, /signed pdf/);
    press('Return');
    await screen.findAllByText(/returned the release/);
    expect((await sent())[0].body).not.toHaveProperty('issue_id');
  });
  it('a double press sends one request and both buttons are off while it runs', async () => {
    let release: () => void = () => undefined;
    gate = new Promise((resolve) => (release = resolve));
    await open(4801);
    press('Ready to release');
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(button('Working…').disabled).toBe(true);
    expect(button('Return').disabled).toBe(true);
    fireEvent.click(button('Working…'));
    fireEvent.click(button('Working…'));
    release();
    await screen.findAllByText(/Approved by PMO Lead/);
    expect(writes()).toHaveLength(1);
  });
  it('the page follows the line on: after the approval the release station is current', async () => {
    await open(4801);
    press('Ready to release');
    await screen.findByText(/The PMO Lead’s decision is in\. Prepare the release readiness record/);
    expect(within(bar()).getAllByText('Done')).toHaveLength(2);
  });
});

describe('errors say what happened and never retry by themselves (AC13, AC24)', () => {
  const fail = async (name: string, expected: RegExp | string, extra?: () => void) => {
    await open(4801);
    scenario = name;
    press('Ready to release');
    expect((await screen.findAllByText(expected, { exact: false })).length).toBeGreaterThan(0);
    extra?.();
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(1);
  };
  it('403 forbidden: "You can’t do this." with the server message', () => fail('w403', /You can’t do this\. Only the PMO Lead can decide this\./));
  it('csrf_failed: "Press the button again", one session read, no second write', () => fail('w403csrf', /Press the button again/));
  it('409: the change notice, and the page re-read', () => fail('w409', /This changed while you were working/));
  it('422: the server message and the first field message', () => fail('w422', /The request was not accepted\. A note is needed to return a release\./));
  it('429: "Try again shortly."', () => fail('w429', 'Try again shortly.'));
  it('503 leaves the result uncertain', () => fail('w503', /We couldn’t confirm that this happened\./));
  it('500: "We couldn’t confirm…" and the buttons stay locked', () => fail('w500', /We couldn’t confirm that this happened\. Check the page before trying again\./, () => expect(button('Ready to release').disabled).toBe(true)));
  it('a lost answer after the write ran: the re-read shows the decision, no second write', async () => {
    await open(4801);
    scenario = 'wdrop';
    press('Ready to release');
    await screen.findByText(/The PMO Lead’s decision is in\. Prepare the release readiness record/);
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(1);
  });
  it('a lost answer before the write ran: locked with the words, never sent again', async () => {
    await open(4801);
    scenario = 'wdrop0';
    press('Ready to release');
    await screen.findByText(/We couldn’t confirm that this happened/);
    expect(button('Ready to release').disabled).toBe(true);
    expect(button('Return').disabled).toBe(true);
    press('Ready to release');
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(1);
  });
});

describe('prepare readiness (AC17)', () => {
  it('4808 sends one request with the tokens and the re-read says the readiness record is prepared', async () => {
    await open(4808, 'Release readiness');
    press('Prepare release readiness');
    await waitFor(() => expect(within(screen.getByLabelText('Receipt')).getByText('Readiness record').nextSibling?.textContent).toBe('1 record'));
    expect(await sent()).toEqual([{ path: '/api/v1/work/4808/release-register', body: { action: 'prepare_readiness', expected_revision: 6, case_revision: 41 } }]);
    expect(screen.queryByRole('button', { name: 'Prepare release readiness' })).toBeNull();
  });
  it('4809 has no such button', async () => {
    await open(4809, 'Waiting for the release readiness record to be prepared.');
    expect(screen.queryByRole('button', { name: 'Prepare release readiness' })).toBeNull();
  });
  it('a lost answer locks the button', async () => {
    await open(4808, 'Release readiness');
    scenario = 'wdrop0';
    press('Prepare release readiness');
    await screen.findByText(/We couldn’t confirm that this happened/);
    expect(button('Prepare release readiness').disabled).toBe(true);
  });
});

describe('record the release (AC18 to AC21)', () => {
  const file = () => new File(['%PDF-1.4 release'], 'release.pdf', { type: 'application/pdf' });
  const fill = async () => {
    setWhen('Release date and time', '2026-11-26T10:30');
    type('Release name', 'REL-2026-045');
    type('Note', 'Released to production');
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file()] } });
    await uploaded();
  };
  it('4810 shows the form; the button stays off until everything is set', async () => {
    await open(4810, 'The release record');
    const submit = () => within(screen.getByLabelText('Receipt')).getByRole('button', { name: 'Record the release' }) as HTMLButtonElement;
    expect(submit().disabled).toBe(true);
    setWhen('Release date and time', '2026-11-26T10:30');
    expect(submit().disabled).toBe(true);
    type('Release name', 'REL-2026-045');
    type('Note', 'Released to production');
    expect(submit().disabled).toBe(true);
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, { target: { files: [file()] } });
    await uploaded();
    expect(submit().disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('I have checked this file is the release record'));
    expect(submit().disabled).toBe(false);
    submit().click();
    await screen.findAllByText(/REL-2026-045/);
    await waitFor(() => expect(within(bar()).getAllByText('Done')).toHaveLength(3));
    expect(screen.queryByRole('button', { name: 'Record the release' })).toBeNull();
  });
  it('what was released and who is told are PSL to confirm, not invented', async () => {
    await open(4810, 'The release record');
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole('group', { name: 'People told' }).textContent).toBe('Who is told of a release is not set up yet.');
  });
  it('uploads to the item\'s case, then sends observe_release with the upload id and never an evidence id', async () => {
    await open(4810, 'The release record');
    await fill();
    fireEvent.click(screen.getByLabelText('I have checked this file is the release record'));
    press('Record the release');
    await screen.findAllByText(/REL-2026-045/);
    expect(posts(/\/files$/).map(([r]) => new URL(r.url).pathname)).toEqual(['/api/v1/cases/00000000-0000-4000-8000-000000004810/files']);
    const [{ body }] = await sent();
    expect(body).toEqual({
      action: 'observe_release',
      expected_revision: 6,
      case_revision: 41,
      readiness_id: 71,
      released_at: new Date('2026-11-26T10:30').toISOString(),
      reference: 'REL-2026-045',
      upload_id: 8001,
      checked: true,
      note: 'Released to production',
      environment: null,
      private_log_id: null,
    });
    expect(body).not.toHaveProperty('evidence_id');
  });
  it('a lost answer after the release ran shows it recorded from the re-read; none is sent twice (AC20)', async () => {
    await open(4810, 'The release record');
    await fill();
    fireEvent.click(screen.getByLabelText('I have checked this file is the release record'));
    scenario = 'wdrop';
    press('Record the release');
    await screen.findAllByText(/REL-2026-045/);
    expect(writes()).toHaveLength(1);
  });
  it('a lost answer before it ran locks the form with the words and sends no second write', async () => {
    await open(4810, 'The release record');
    await fill();
    fireEvent.click(screen.getByLabelText('I have checked this file is the release record'));
    scenario = 'wdrop0';
    press('Record the release');
    await screen.findByText(/We couldn’t confirm that this happened/);
    expect(button('Record the release').disabled).toBe(true);
    press('Record the release');
    await new Promise((r) => setTimeout(r, 30));
    expect(writes()).toHaveLength(1);
  });
  it('4811 shows the recorded release and no form (AC21)', async () => {
    await open(4811, 'Release recorded');
    expect(screen.queryByRole('button', { name: 'Record the release' })).toBeNull();
    expect(screen.getByRole('group', { name: 'Release name' }).textContent).toBe('REL-2026-044');
    expect(screen.queryByRole('textbox', { name: 'Release name' })).toBeNull();
  });
  it('4801 draws no record form', async () => {
    await open(4801);
    expect(screen.queryByRole('textbox', { name: 'Release name' })).toBeNull();
  });
});

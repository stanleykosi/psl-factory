// @vitest-environment jsdom
// 10 Dec 2026 (L07 boards): the seven station pages of a change request against the live-shaped mock (mock/change-live.mjs) and the write safety rules.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { CHANGE_PATH, changeLive, resetChangeLive } from '../mock/change-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4901', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const calls = () => fetchStub.mock.calls.map(([r]) => ({ method: r.method, path: new URL(r.url).pathname }));
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST');
const WRITES = /\/work\/\d+\/change$/;
const writes = () => posts().filter(([r]) => WRITES.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetChangeLive();
  scenario = undefined;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const args = { method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'finance_lead', rawBytes };
    if (!CHANGE_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const reply = changeLive(args) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string = 'Receipt') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByLabelText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const press = (name: string | RegExp) => fireEvent.click(button(name));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const choose = (label: string | RegExp, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const quiet = () => new Promise((r) => setTimeout(r, 30));
const radio = (group: string, name: string) => within(screen.getByRole('radiogroup', { name: group })).getByRole('radio', { name });
const bar = () => within(screen.getByRole('list', { name: /^Change stations in order/ }));
const atStation = (name: RegExp) => fireEvent.click(bar().getByRole('button', { name }));

describe('the station bar', () => {
  it('shows the board’s seven stations; the logged change is done and the current one is Impact', async () => {
    await open(4901);
    expect(bar().getAllByRole('listitem')).toHaveLength(7);
    const text = bar().getAllByRole('listitem').map((li) => li.textContent ?? '');
    expect(text[0]).toMatch(/The change.*Done/);
    expect(text[1]).toMatch(/Impact.*Your turn/);
    expect(text[6]).toMatch(/Close with signatures/);
    expect(calls().filter((c) => c.method !== 'GET')).toEqual([]);
  });
  it('a past station opens read only: the change as logged, no write control', async () => {
    await open(4901);
    atStation(/The change/);
    expect(screen.getByRole('group', { name: 'Logged by' }).textContent).toContain('Ada Okafor');
    expect(screen.getByRole('radiogroup', { name: 'Category' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Confirm row|Approve|Record/ })).toBeNull();
  });
  it('4999 reads "This record is unavailable."', async () => {
    render(<ToastProvider><LiveWorkItemView id="4999" tab="overview" /></ToastProvider>);
    expect((await screen.findAllByText('This record is unavailable.')).length).toBeGreaterThan(0);
  });
});

describe('Impact: the four teams in one grid', () => {
  it('4901: three teams recorded with what they answered, Security open; unknown is never No', async () => {
    await open(4901);
    expect(screen.getByText('3 OF 4 TEAMS RECORDED')).toBeTruthy();
    expect(radio('Engineering adds cost', 'Yes').getAttribute('aria-checked')).toBe('true');
    expect(radio('QA adds cost', 'Yes').getAttribute('aria-checked')).toBe('false');
    expect(radio('QA affects the client', 'Yes').getAttribute('aria-checked')).toBe('false');
    expect(radio('QA affects the client', 'No').getAttribute('aria-checked')).toBe('false');
    expect(screen.getAllByRole('button', { name: /^Record .* assessment$/ })).toHaveLength(1);
    expect(screen.getByText('Team rows recorded').nextSibling?.textContent).toBe('3 of 4');
  });
  it('4912 (nothing recorded): every team can be assessed; the total says not recorded, never 0', async () => {
    await open(4912);
    expect(screen.getAllByRole('button', { name: /^Record .* assessment$/ })).toHaveLength(4);
    expect(screen.getByText('Total effort').nextSibling?.textContent).toBe('Not recorded');
  });
  it('sends one request with every contract key; the row reads Recorded only after the re-read', async () => {
    await open(4901);
    expect(button('Record Security assessment').disabled).toBe(true);
    fireEvent.click(radio('Security adds cost', 'No'));
    fireEvent.click(radio('Security moves the timeline', 'No'));
    fireEvent.click(radio('Security affects the client', 'Yes'));
    fireEvent.change(screen.getByRole('textbox', { name: 'Security days' }), { target: { value: '0.5' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Security assessment' }), { target: { value: 'Uses the existing SMS provider.' } });
    choose('Security proof', /security assessment/);
    for (const k of ['discipline', 'timeline', 'cost and resource', 'risk', 'dependency']) type(new RegExp(`^Security ${k} note`), `${k} text`);
    expect(button('Record Security assessment').disabled).toBe(false);
    press('Record Security assessment');
    await waitFor(() => expect(writes()).toHaveLength(1));
    await screen.findAllByLabelText('Receipt');
    const [one] = await sent();
    expect(one.path).toBe('/api/v1/work/4901/change');
    expect(one.body).toMatchObject({ action: 'assess', contributor: 'Security', cost_impact: false, timeline_impact: false, client_facing: true, production_impact: null, effort_person_days: '0.5', evidence: 7901, note: 'Uses the existing SMS provider.', proof_upload: null });
    expect(writes()).toHaveLength(1);
  });
  it('no answer is chosen ahead: until every question is answered the button is off', async () => {
    await open(4901);
    fireEvent.change(screen.getByRole('textbox', { name: 'Security assessment' }), { target: { value: 'Note.' } });
    expect(button('Record Security assessment').disabled).toBe(true);
  });
  it('4908 (no proof recorded): the row says so, the button is off and nothing is sent', async () => {
    await open(4908);
    expect(screen.getAllByText('No proof file is recorded for this case yet').length).toBeGreaterThan(0);
    expect(button('Record Security assessment').disabled).toBe(true);
    expect(writes()).toHaveLength(0);
  });
  it('4905 (read only for the caller): the grid draws and no write control exists', async () => {
    await open(4905);
    expect(screen.queryByRole('button', { name: /^Record|Approve|Return|Reject/ })).toBeNull();
  });
});

describe('Decide', () => {
  const prepare = (role: string, note = 'The client agreed by email.') => {
    choose(`${role} proof`, /meeting minutes/);
    type(`${role} note`, note);
  };
  it('4902: the deciders are the roles the read returns, and only rows with verdicts have controls', async () => {
    await open(4902);
    expect(screen.getByText('2 of 5 approved')).toBeTruthy();
    for (const r of ['Product', 'Engineering', 'Client', 'Engineering Lead', 'Security Manager']) expect(screen.getAllByRole('group', { name: `${r} decision` })[0]).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Reject for Client' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /for Product$/ })).toBeNull();
  });
  it('approve needs a note and a listed proof; one exact body goes and the row reads Approved only after the re-read', async () => {
    await open(4902);
    expect(button('Approve for Client').disabled).toBe(true);
    prepare('Client');
    press('Approve for Client');
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    expect(await sent()).toEqual([{ path: '/api/v1/work/4902/change', body: { action: 'decide', expected_revision: 6, case_revision: 41, change_version_id: 2, role: 'Client', verdict: 'approve', evidence: 7902, note: 'The client agreed by email.' } }]);
  });
  it('return asks for confirmation: Cancel sends nothing, the confirm sends one request with the note', async () => {
    await open(4902);
    prepare('Client', 'Not this phase.');
    press('Return for Client');
    expect(within(screen.getByRole('alertdialog')).getByText('Not this phase.')).toBeTruthy();
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }));
    await quiet();
    expect(writes()).toHaveLength(0);
    press('Return for Client');
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Return' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ action: 'decide', role: 'Client', verdict: 'return', note: 'Not this phase.', evidence: 7902 });
  });
  it('a double click in one tick sends one request', async () => {
    await open(4902);
    prepare('Client');
    const b = button('Approve for Client');
    fireEvent.click(b);
    fireEvent.click(b);
    await waitFor(() => expect(screen.getByText('3 of 5 approved')).toBeTruthy());
    expect(writes()).toHaveLength(1);
  });
  it('a 409 keeps the typed note and sends nothing by itself', async () => {
    await open(4902);
    prepare('Client');
    scenario = 'w409';
    press('Approve for Client');
    await screen.findByText(/This changed while you were working/);
    expect((screen.getByLabelText('Client note') as HTMLTextAreaElement).value).toBe('The client agreed by email.');
    await quiet();
    expect(writes()).toHaveLength(1);
  });
  it('a lost answer before the write ran locks every change control; it is never sent again', async () => {
    await open(4902);
    prepare('Client');
    scenario = 'wdrop0';
    press('Approve for Client');
    await screen.findByText('Check again');
    expect(button('Approve for Client').disabled).toBe(true);
    await quiet();
    expect(writes()).toHaveLength(1);
  });
});

describe('Authorise', () => {
  it('4904: the choices are the read’s, a confirm step says what it commits, and one request goes with the chosen item', async () => {
    await open(4904);
    fireEvent.click(screen.getByRole('combobox', { name: /Linked commercial item/ }));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Commercial item #11', 'Commercial item #12']);
    fireEvent.click(screen.getByRole('option', { name: 'Commercial item #12' }));
    press('Authorise the change');
    expect(within(screen.getByRole('alertdialog')).getByText('This commits the change. It cannot be undone here.')).toBeTruthy();
    expect(writes()).toHaveLength(0);
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Record authorisation' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/4904/change', body: { action: 'authorize', expected_revision: 6, case_revision: 41, change_version_id: 4, commercial: 12 } }]);
  });
  it('4913: a change that adds cost with no commercial item is held: the price says PSL to confirm and the button is off', async () => {
    await open(4913);
    expect(screen.getByText('HELD · PRICE RULE NEEDED')).toBeTruthy();
    expect(screen.getAllByText('PSL to confirm').length).toBeGreaterThan(0);
    expect(button('Authorise the change').disabled).toBe(true);
  });
});

describe('Change notice, Execution and Close', () => {
  it('7701: the notice says Not delivered yet and offers the three reviews', async () => {
    await open(7701);
    expect(screen.getAllByText('Not delivered yet').length).toBeGreaterThan(0);
    for (const v of ['Approve', 'Return', 'Reject']) expect(screen.getByRole('button', { name: `${v} the change notice` })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Published/);
  });
  it('7702: Delivered only because a receipt is listed, and no review control', async () => {
    await open(7702);
    expect(screen.getAllByText('Delivered').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /the change notice$/ })).toBeNull();
  });
  it('7704: the execution step offers its form; nothing is shown as recorded that the read does not say', async () => {
    await open(7704);
    expect(screen.getByRole('combobox', { name: 'Which step' })).toBeTruthy();
    expect(screen.getAllByText('Not shown yet').length).toBe(4);
  });
  it('7706: the go-live note is reviewed on the Execution station', async () => {
    await open(7706);
    expect(screen.getByRole('button', { name: 'Approve the go-live note' })).toBeTruthy();
  });
  it('7708: Close opens with the signature form already open; 7710 reads Closed with no form', async () => {
    await open(7708);
    expect(screen.getByRole('combobox', { name: 'How it is signed' })).toBeTruthy();
    cleanup();
    await open(7710);
    expect(screen.getAllByText('Closed').length).toBeGreaterThan(0);
    expect(screen.queryByRole('combobox', { name: 'How it is signed' })).toBeNull();
  });
});

describe('row rules', () => {
  it('the grid has no source chips and no Keep, Edit or Remove buttons', async () => {
    await open(4912);
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)$/ })).toBeNull();
    expect(document.querySelector('.st-source, .sl-chip')).toBeNull();
    expect(document.querySelector('.cs-grid--head')).toBeTruthy();
  });
  it('on a phone the grid is a card per team with each cell labelled, and the bar is the phone bar', async () => {
    window.matchMedia = ((q: string) => ({ matches: /max-width/.test(q), media: q, addEventListener: () => undefined, removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined, onchange: null, dispatchEvent: () => false })) as never;
    await open(4912);
    expect(document.querySelectorAll('.cs-cell[data-label]').length).toBeGreaterThan(0);
    expect(document.querySelector('.st-phonebar')).toBeTruthy();
  });
});

describe('Notice, Execution and Close: the board layout (rows in the panel, the buttons in the confirm bar)', () => {
  beforeEach(() => vi.stubGlobal('matchMedia', (q: string) => ({ matches: false, media: q, addEventListener: () => {}, removeEventListener: () => {} })));
  const receipt = () => screen.getByRole('complementary', { name: 'Receipt' });
  const panel = (name: string) => screen.getByRole('region', { name });

  it('the notice: rows in the station panel, the review buttons in the receipt’s confirm bar, and no old form blocks', async () => {
    await open(7701);
    const sum = receipt();
    for (const v of ['Approve', 'Return', 'Reject']) expect(within(sum).getByRole('button', { name: `${v} the change notice` })).toBeTruthy();
    expect(within(panel('Change notice')).queryByRole('button', { name: /the change notice$/ })).toBeNull();
    expect(document.querySelector('.wr-block')).toBeNull();
    // the review note is a row of the panel
    expect(within(panel('Change notice')).getByLabelText('Change notice review note')).toBeTruthy();
    // what is held stays PSL to confirm: the wording, the price and the PDF
    expect(within(panel('Change notice')).getAllByText(/PSL to confirm/).length).toBeGreaterThan(0);
    expect(within(sum).getByText('Download PDF').nextSibling?.textContent).toBe('PSL to confirm');
    expect(within(sum).getByText('Names the change and the module')).toBeTruthy();
  });

  it('the execution step: its form is rows, Record evidence is in the receipt, and the per-step evidence is held', async () => {
    await open(7704);
    expect(within(panel('Execution and go-live evidence')).getByRole('combobox', { name: 'Which step' })).toBeTruthy();
    expect(within(receipt()).getByRole('button', { name: 'Record evidence' })).toBeTruthy();
    expect(within(panel('Execution and go-live evidence')).queryByRole('button', { name: 'Record evidence' })).toBeNull();
    expect(screen.getByText(/What Tola finds in the project records for each step is PSL to confirm/)).toBeTruthy();
    expect(document.querySelector('.wr-block')).toBeNull();
  });

  it('the close: both signatures are rows, Close the change is in the receipt, and a closed change offers only Restart there', async () => {
    await open(7708);
    expect(within(receipt()).getByRole('button', { name: 'Close the change' })).toBeTruthy();
    expect(within(panel('Close with signatures')).getByRole('combobox', { name: 'PM signature proof' })).toBeTruthy();
    expect(within(panel('Close with signatures')).queryByRole('button', { name: 'Close the change' })).toBeNull();
    expect(document.querySelector('.wr-block')).toBeNull();
    cleanup();
    await open(7710);
    expect(within(receipt()).getByRole('button', { name: 'Restart' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Close the change' })).toBeNull();
  });

  it('a past station reads the record and offers nothing to change', async () => {
    await open(7710);
    atStation(/Change notice/);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Reject) the/ })).toBeNull();
    expect(screen.queryByLabelText('Change notice review note')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Record evidence' })).toBeNull();
  });
});

describe('Notice, Execution and Close on a phone', () => {
  beforeEach(() => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} })));
  it('the review buttons sit in the sticky bar and the note is a row of the station', async () => {
    await open(7701);
    const sticky = screen.getByRole('region', { name: 'Your action' });
    for (const v of ['Approve', 'Return', 'Reject']) expect(within(sticky).getByRole('button', { name: `${v} the change notice` })).toBeTruthy();
    expect(screen.getByLabelText('Change notice review note')).toBeTruthy();
  });
});

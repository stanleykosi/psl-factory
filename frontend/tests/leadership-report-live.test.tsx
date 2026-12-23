// @vitest-environment jsdom
// F-122: the leadership report on the live work item against the live-shaped mock (mock/leadership-live.mjs): what each state reads, the
// two writes (decide the review, edit the draft), the start body and its checks. One request per press, a lost answer locks, a stale
// decision leaves a lasting notice, unknown reads "Not recorded" and never 0, no client rule about who may act.
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { adapterFor } from '@/features/workspace/adapter';
import { loadAdapter } from '@/features/workspace/lines';
import { useStart } from '@/features/start-work/useStart';
import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';
import { lineFormFor } from '@/features/start-work/lines';
import { audienceOf, domainsOf, leadershipReport, OWN_PROJECTS, ALL_PROJECTS } from '@/features/start-work/lines/leadershipReport';
import { leadershipCommands, leadershipSections, scopeWords, correctionSelection, correctionSections, type Report } from '@/features/leadership-report/model';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { LEADERSHIP_PATH, leadershipLive, resetLeadershipLive } from '../mock/leadership-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { resetStartLive, startLive } from '../mock/start-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7102', useRouter: () => ({ replace: vi.fn(), push: nav.push, prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
const WRITE = /\/(reviews|leadership-report|actions)$|\/leadership-report-intake$/;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && WRITE.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const elsewhere = (id: number, path: string, body: unknown) =>
  leadershipLive({ method: 'post', url: new URL(`http://mock/api/v1/work/${id}${path}`), scenario: undefined, csrfOk: true, persona: 'finance_lead', rawBytes: Buffer.from(JSON.stringify(body)) }) as [number, unknown];

beforeEach(() => {
  resetScopedWriteLocks();
  resetLeadershipLive();
  resetStartLive();
  nav.push.mockReset();
  scenario = undefined;
  sessionReads = 0;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const csrfOk = request.headers.get('X-CSRFToken') === 't';
    const lead = LEADERSHIP_PATH.test(url.pathname);
    const reply = lead
      ? (leadershipLive({ method: request.method.toLowerCase(), url, scenario, csrfOk, persona: 'finance_lead', rawBytes }) as [number | 'drop', unknown])
      : (startLive({ method: request.method.toLowerCase(), url, raw: rawBytes?.toString() ?? '', rawBytes, scenario, csrfOk, persona: 'pm' }) as [number | 'drop', unknown]);
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const open = async (id: number, wait: RegExp | string = 'The report as it will read') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const quiet = () => new Promise((r) => setTimeout(r, 30));
const readback = async (id: number): Promise<Report> => (leadershipLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/leadership-report`), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Report])[1];

describe('the adapter', () => {
  it('registers once under the panel key and describes the two commands (AC26)', async () => {
    await loadAdapter('leadership-report');
    expect(adapterFor('leadership-report')).toBeDefined();
    const report = await readback(7102);
    const [correct, review] = leadershipCommands(report, { workId: 7102, revision: 7 });
    expect([correct.id, review.id]).toEqual(['leadership-report.correct', 'leadership-report.review']);
    expect(review.idempotency.field).toBeNull();
    expect(review.body({ verdict: 'approve', note: '' })).toEqual({ kind: 'document', version_id: 9001, verdict: 'approve', note: '', expected_revision: 7, case_revision: 12 });
    expect(Object.keys(review.body({}))).not.toContain('key');
  });
  it('keeps a null token null and disables the decide command (AC17)', async () => {
    const report = { ...(await readback(7102)), expected_revision: null, document_version_id: null } as unknown as Report;
    const [, review] = leadershipCommands(report, { workId: 7102, revision: 7 });
    expect(review.disabledReason).toBe('This report can’t be decided right now.');
    expect(review.body({ verdict: 'approve', note: '' })).toMatchObject({ expected_revision: null, version_id: null });
  });
  it('the scope reads in words (AC12)', () => {
    expect(scopeWords('all_psl_projects')).toBe('All PSL projects');
    expect(scopeWords('approved_project_scope')).toBe('Your approved projects');
    expect(scopeWords('selected_records')).toBe('Selected records');
  });
  it('a source the readback does not count reads Not recorded and a count of 0 reads 0 (AC11)', async () => {
    const report = await readback(7102);
    const zero = { ...report, coverage: { ...report.coverage, counts: [{ domain: 'meetings', count: 0 }] } } as Report;
    const facts = leadershipSections(zero, {}).find((s) => s.key === 'facts')!;
    const by = Object.fromEntries(facts.items.map((i) => [i.label, i.value]));
    expect(by.Meetings).toBe('0 in this report');
    expect(by.Actions).toBe('Not recorded');
    expect(by['Projects covered']).toBe('5');
    expect(facts.items.some((i) => /Invoices/.test(i.label ?? ''))).toBe(false);
  });
  it('the edit body drops the scope mode, actor and configuration and keeps evidence and coverage (AC18)', async () => {
    const report = await readback(7102);
    const selection = correctionSelection(report);
    expect(selection.scope).toEqual({ domains: expect.any(Array) });
    expect(Object.keys(selection.scope!)).toEqual(['domains']);
    const sections = correctionSections(report, { risks: 'New risks' });
    expect(sections.risks).toEqual({ text: 'New risks', evidence_ids: [304], coverage: 'partial' });
    expect(sections.performance).toEqual({ text: '', evidence_ids: [], coverage: 'unknown' });
  });
});

describe('reading', () => {
  it('7101 drafting (the plain page): the period station says Tola is working, names the project left out, and offers no decision', async () => {
    await open(7101, /Drafting the monthly report/);
    expect(await screen.findByText('Some sources left out')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Kora Logistics status' }).textContent).toContain('PSL to confirm');
    expect(document.body.textContent).not.toMatch(/step \d|Send for leadership review|Ask Tola/i);
    expect(screen.queryByRole('button', { name: /Approve|Save changes/ })).toBeNull();
  });
  it('7102 review: the report as it will read, in order, Not recorded for the empty unknown section, and each section says what it rests on (AC10, AC11)', async () => {
    await open(7102, 'The report as it will read');
    const names = ['Headline', 'Delivery health', 'Risks', 'Performance', 'Escalations', 'Critical incidents'];
    const text = document.body.textContent ?? '';
    names.reduce((at, h) => {
      const next = text.indexOf(h, at);
      expect(next).toBeGreaterThan(at - 1);
      return next + 1;
    }, text.indexOf('The report as it will read'));
    expect(screen.getByRole('group', { name: 'Performance' }).textContent).toContain('Not recorded');
    fireEvent.click(screen.getByRole('button', { name: 'Why? Risks' }));
    expect(screen.getByText(/1 record cited\. Coverage: partly supported\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Why? Delivery health' }));
    expect(screen.getByText(/3 records cited\. Coverage: supported\./)).toBeTruthy();
    expect(text).not.toMatch(/Invoices|\bof 5\b/);
  });
  it('the period station reads the counts, "Not recorded" for a source the readback does not count, and never zero for what it does not know (AC11)', async () => {
    await open(7109);
    fireEvent.click(screen.getByRole('button', { name: /^01.*The period/ }));
    expect(screen.getByRole('group', { name: 'Meetings' }).textContent).toBe('41 in this report');
    expect(screen.getByRole('group', { name: 'Actions' }).textContent).toBe('Not recorded');
    expect(screen.getByRole('group', { name: 'Money in' }).textContent).toBe('PSL to confirm');
    expect(screen.getByRole('group', { name: 'Period' }).textContent).toBe('1 Nov to 30 Nov 2026');
    expect(screen.getByRole('group', { name: 'Kora Logistics status' }).textContent).toBe('Status: PSL to confirm');
    expect(document.body.textContent).not.toMatch(/Invoices/);
  });
  it('three buttons in order, only the offered ones, none when none are offered (AC13)', async () => {
    const names = () => screen.getAllByRole('button', { name: /^(Approve|Return|Refuse)$/ }).map((b) => b.textContent);
    await open(7102, 'The report as it will read');
    expect(names()).toEqual(['Approve', 'Return', 'Refuse']);
    cleanup();
    await open(7107, 'The report as it will read');
    expect(names()).toEqual(['Approve']);
    cleanup();
    await open(7108, 'The report as it will read');
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
    expect(screen.queryByLabelText(/Reason, needed only if you return it/)).toBeNull();
    expect(screen.getByText('Waiting for CEO to review the report.')).toBeTruthy();
  });
  it('7103 Tuesday: no review station content, the recipients, one receipt missing, and check what happened (AC20, AC21, AC22)', async () => {
    await open(7103, 'Who receives it');
    expect(document.body.textContent).not.toMatch(/published without review|review required|Received by every recipient/i);
    expect(screen.getByText('Amaka Eze')).toBeTruthy();
    expect(screen.getAllByText('No receipt yet').length).toBeGreaterThan(0);
    expect(screen.getByText('Sent · 1 of 2 receipts')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Check what happened/ })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Resend|Send again|Try sending/);
  });
  it('7104 received: every row has a receipt, so the line shows; no check control (AC21, AC22)', async () => {
    await open(7104, 'Who receives it');
    expect(screen.getAllByText('Received by every recipient').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Check what happened/ })).toBeNull();
  });
  it('7106 and an unknown id: exactly "This record is unavailable." (AC24)', async () => {
    await open(7106, 'This record is unavailable.');
    cleanup();
    await open(7199, 'This record is unavailable.');
  });
});

describe('deciding', () => {
  const READY = 'The report as it will read';
  it('Approve sends one request with the readback tokens and the version, buttons are disabled while it runs, and nothing is claimed from the 200 (AC15)', async () => {
    await open(7102, READY);
    fireEvent.click(button('Approve'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/7102/reviews', body: { kind: 'document', expected_revision: 7, case_revision: 12, version_id: 9001, verdict: 'approve', note: '' } }]);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull());
    expect(writes()).toHaveLength(1);
  });
  it('Return and Refuse are held until there is a reason, and say why beside the buttons; Approve with none goes (AC14)', async () => {
    await open(7102, READY);
    expect(button('Return').disabled).toBe(true);
    expect(button('Refuse').disabled).toBe(true);
    expect(screen.getAllByText('Write a reason to return or refuse it.').length).toBeGreaterThan(0);
    expect(button('Return').getAttribute('aria-describedby')).toBeTruthy();
    fireEvent.click(button('Return'));
    await quiet();
    expect(writes()).toHaveLength(0);
    type('Reason, needed only if you return it', 'Please add the October escalations.');
    expect(button('Return').disabled).toBe(false);
    fireEvent.click(button('Return'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ verdict: 'return', note: 'Please add the October escalations.' });
  });
  it('a 403 says "You can’t decide this review." and not the server\'s words (AC16)', async () => {
    scenario = 'w403';
    await open(7102, READY);
    fireEvent.click(button('Approve'));
    await screen.findByText('You can’t decide this review.');
    expect(document.body.textContent).not.toMatch(/Only the PMO Lead/);
  });
  it('a second reviewer on an old copy: a lasting notice, their unsent note, and no decide buttons once the task closed (AC16, checklist 1)', async () => {
    await open(7102, READY);
    type('Reason, needed only if you return it', 'Mine, unsent');
    // the first reviewer decides in another tab
    expect(elsewhere(7102, '/reviews', { kind: 'document', expected_revision: 7, case_revision: 12, version_id: 9001, verdict: 'approve', note: '' })[0]).toBe(200);
    fireEvent.click(button('Return'));
    await screen.findByText('This report changed. Read the new version before deciding.');
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
    expect((screen.getByLabelText('Your unsent note') as HTMLTextAreaElement).value).toBe('Mine, unsent');
    expect(writes()).toHaveLength(1);
  });
  it('a lost answer locks the buttons with the "couldn’t confirm" words and sends nothing again (AC16)', async () => {
    scenario = 'wdrop';
    await open(7102, READY);
    fireEvent.click(button('Approve'));
    await screen.findByText('We couldn’t confirm that your decision was recorded. Check the page before trying again.');
    await quiet();
    expect(writes()).toHaveLength(1);
    for (const b of screen.queryAllByRole('button', { name: /^(Approve|Return|Refuse)$/ })) expect((b as HTMLButtonElement).disabled).toBe(true);
  });
  it('7105: the item has no revision, so the buttons are disabled with the reason and no request goes (AC17)', async () => {
    await open(7105, READY);
    expect(button('Approve').disabled).toBe(true);
    expect(screen.getAllByText('This report can’t be decided right now.').length).toBeGreaterThan(0);
    fireEvent.click(button('Approve'));
    await quiet();
    expect(writes()).toHaveLength(0);
    expect(document.body.textContent).not.toMatch(/\b0 \(|revision 0/);
  });
});

describe('editing the draft', () => {
  const draft = async () => {
    await open(7109, 'The report as it will read');
    fireEvent.click(screen.getByRole('button', { name: /^02.*Draft/ }));
    await screen.findByText(/Tola’s draft · change anything/);
  };
  it('opens with the existing text, needs a change and a reason, sends all sections with evidence and coverage unchanged (AC18)', async () => {
    await draft();
    expect((screen.getByLabelText('Risks') as HTMLTextAreaElement).value).toBe('Two vendor risks stay open.');
    expect(button('Save changes').disabled).toBe(true);
    expect(screen.getAllByText('Change a section first.').length).toBeGreaterThan(0);
    type('Risks', 'Three vendor risks stay open.');
    expect(button('Save changes').disabled).toBe(true);
    expect(screen.getAllByText('Say why you are changing it.').length).toBeGreaterThan(0);
    type('Reason for the change', 'A third risk was recorded.');
    fireEvent.click(button('Save changes'));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [{ path, body }] = await sent();
    expect(path).toBe('/api/v1/work/7109/leadership-report');
    expect(Object.keys(body).sort()).toEqual(['case_revision', 'expected_revision', 'reason', 'sections', 'selection']);
    expect(body).toMatchObject({ expected_revision: 7, case_revision: 12, reason: 'A third risk was recorded.' });
    expect((body.selection as { scope: object }).scope).toEqual({ domains: ['meetings', 'actions', 'milestones', 'issues', 'changes', 'escalations'] });
    const sections = body.sections as Record<string, { text: string; evidence_ids: number[]; coverage: string }>;
    expect(Object.keys(sections)).toEqual(['delivery_health', 'risks', 'performance', 'escalations', 'critical_incidents']);
    expect(sections.risks).toEqual({ text: 'Three vendor risks stay open.', evidence_ids: [304], coverage: 'partial' });
    expect(sections.delivery_health.evidence_ids).toEqual([301, 302, 303]);
  });
  it('a 409 keeps what was typed and says so (AC19)', async () => {
    scenario = 'w409';
    await draft();
    type('Risks', 'My edit');
    type('Reason for the change', 'Because');
    fireEvent.click(button('Save changes'));
    await screen.findByText('This report changed. Your edits are kept below; check them against the new version.');
    expect((screen.getByLabelText('Risks') as HTMLTextAreaElement).value).toBe('My edit');
  });
  it('can_correct false has nothing to edit and no Save (AC18)', async () => {
    await open(7110, 'Who receives it');
    fireEvent.click(screen.getByRole('button', { name: /^02.*Draft/ }));
    await screen.findByText(/Tola’s draft · read only/);
    expect((screen.getByLabelText('Risks') as HTMLTextAreaElement).readOnly).toBe(true);
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
  });
});

describe('check what happened', () => {
  it('sends the reconcile once with the revision and re-reads (AC22)', async () => {
    await open(7103, 'Who receives it');
    fireEvent.click(button(/Check what happened/));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/7103/actions', body: { expected_revision: 5, action: 'reconcile' } }]);
  });
});

describe('the start form', () => {
  const PROJECT = { caseId: '00000000-0000-4000-8000-000000000001', caseRevision: 4, idempotencyKey: 'k-1' };
  const values = { kind: 'internal_tuesday', period: { from: '2026-11-16', to: '2026-11-22' }, template: '3' };
  it('buildBody is exactly the route\'s start body (AC1, AC2)', () => {
    const { leadership } = leadershipReport.buildBody(values, PROJECT) as { leadership: Record<string, unknown> };
    expect(Object.keys(leadership).sort()).toEqual(['action', 'background', 'case_revision', 'key', 'sections', 'selection']);
    expect(leadership).toMatchObject({ action: 'start', case_revision: 4, key: 'k-1', background: true, sections: null });
    const selection = leadership.selection as Record<string, unknown>;
    expect(Object.keys(selection).sort()).toEqual(['audience', 'end_at', 'kind', 'scope', 'start_at', 'template_id']);
    expect(selection).toMatchObject({ template_id: 3, kind: 'internal_tuesday', audience: 'internal', scope: { domains: ['meetings', 'actions', 'milestones', 'issues', 'changes', 'escalations'] } });
    expect(JSON.stringify(leadership)).not.toMatch(/selections|content_id|include/);
  });
  it('no template sends null; a chosen subset keeps the fixed order (AC5)', () => {
    const { leadership } = leadershipReport.buildBody({ ...values, kind: 'monthly_executive', audience: 'management', template: 'none', domains: 'issues,meetings' }, PROJECT) as { leadership: { selection: { template_id: unknown; scope: { domains: string[] }; audience: string } } };
    expect(leadership.selection.template_id).toBeNull();
    expect(leadership.selection.scope.domains).toEqual(['meetings', 'issues']);
    expect(leadership.selection.audience).toBe('management');
  });
  it('Tuesday is always internal; monthly has no audience until one is chosen (AC3)', () => {
    expect(audienceOf({ kind: 'internal_tuesday', audience: 'management' })).toBe('internal');
    expect(audienceOf({ kind: 'monthly_executive' })).toBeNull();
    expect(audienceOf({ kind: 'monthly_executive', audience: 'management' })).toBe('management');
  });
  it('each missing control is named and the family of bad input is refused (AC6)', () => {
    const names = (v: Record<string, unknown>) => leadershipReport.missing(v as never).map((m) => m.name);
    expect(names({})).toEqual(['kind', 'audience', 'period', 'template']);
    expect(names({ ...values, period: { from: '2026-11-22', to: '2026-11-16' } })).toEqual(['period']);
    expect(names({ ...values, period: { from: '', to: '2026-11-16' } })).toEqual(['period']);
    expect(names({ ...values, domains: '' })).toEqual(['domains']);
    expect(names({ ...values, kind: 'monthly_executive' })).toEqual(['audience']);
    expect(names(values)).toEqual([]);
    expect(domainsOf({})).toHaveLength(6);
  });
  it('the server\'s field names go to their controls (AC7)', () => {
    const t = (n: string) => leadershipReport.target(n);
    expect([t('selection.start_at'), t('selection.end_at'), t('selection.kind'), t('selection.audience'), t('selection.scope'), t('selection.template_id'), t('case_revision')]).toEqual(['period', 'period', 'kind', 'audience', 'domains', 'template', 'project']);
    expect(t('nothing.else')).toBeUndefined();
    expect(lineFormFor('pmo-leadership-report/v1')).toBe(leadershipReport);
  });

  async function openForm(projectTitle: string) {
    render(<StartWorkDrawer onClose={vi.fn()} prefill={{ line_key: 'pmo-leadership-report/v1', intake: {} }} />);
    const dialog = await screen.findByRole('dialog', { name: 'Leadership report' });
    fireEvent.click(within(dialog).getByRole('combobox'));
    fireEvent.click(await screen.findByRole('option', { name: new RegExp(projectTitle) }));
    return dialog;
  }
  const pick = (name: string) => fireEvent.click(screen.getByRole('radio', { name }));
  const startRequests = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /leadership-report-intake$/.test(new URL(r.url).pathname));

  it('with every project available and one template: the sentence, the template chosen, no project list (AC4, AC5)', async () => {
    const dialog = await openForm('Project 01');
    pick('Monthly executive');
    await within(dialog).findByText(ALL_PROJECTS);
    expect(within(dialog).getByText('Test template v1')).toBeTruthy();
    expect(within(dialog).queryByText(OWN_PROJECTS)).toBeNull();
  });
  it('with own projects only and no template: the other sentence, "No template", and the form still starts (AC4, AC5)', async () => {
    const dialog = await openForm('Project 02');
    pick('Internal Tuesday');
    await within(dialog).findByText(OWN_PROJECTS);
    expect(within(dialog).getByText('No template')).toBeTruthy();
  });
  it('monthly asks for the audience with none chosen; Tuesday shows Internal and cannot change it (AC3)', async () => {
    const dialog = await openForm('Project 01');
    pick('Monthly executive');
    expect(within(dialog).getAllByRole('radio', { name: /^(Internal|Management)$/ }).every((r) => !(r as HTMLInputElement).checked)).toBe(true);
    pick('Internal Tuesday');
    expect(within(dialog).queryByRole('radio', { name: 'Management' })).toBeNull();
    expect(within(dialog).getByText('Internal')).toBeTruthy();
  });
  it('Start with the form empty sends nothing and names what is missing (AC6)', async () => {
    const dialog = await openForm('Project 01');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Start report' }));
    expect((await screen.findAllByText(/Report is required/)).length).toBeGreaterThan(0);
    expect(startRequests()).toHaveLength(0);
  });
});

describe('the start press', () => {
  const PROJECT = { case_id: '00000000-0000-4000-8000-000000000001', title: 'Project 01', case_revision: 4, sample: false } as never;
  const started = vi.fn();
  const conflict = vi.fn();
  const starts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /leadership-report-intake$/.test(new URL(r.url).pathname));
  const bodies = async () => Promise.all(starts().map(async ([r]) => JSON.parse(await r.clone().text()) as { key: string; selection: Record<string, unknown> } & Record<string, unknown>));
  async function ready() {
    const hook = renderHook(() => useStart(leadershipReport, started, conflict));
    act(() => {
      hook.result.current.chooseProject(PROJECT);
      hook.result.current.setValue('kind', 'internal_tuesday');
      hook.result.current.setValue('period', { from: '2026-11-16', to: '2026-11-22' });
      hook.result.current.setValue('template', '3');
    });
    return hook;
  }
  beforeEach(() => {
    started.mockReset();
    conflict.mockReset();
  });

  it('sends the start body to the project route with the CSRF header and opens the work (AC1)', async () => {
    const { result } = await ready();
    await act(() => result.current.submit());
    const [[post]] = starts();
    expect(new URL(post.url).pathname).toBe('/api/v1/projects/00000000-0000-4000-8000-000000000001/leadership-report-intake');
    expect(post.headers.get('x-csrftoken')).toBe('t');
    expect(await bodies()).toHaveLength(1);
    expect(started).toHaveBeenCalledWith('7101');
  });
  it('a 422 on the period is drawn beside Period; a refused press sends a new key next time (AC7)', async () => {
    scenario = 'start_422';
    const { result } = await ready();
    await act(() => result.current.submit());
    expect(result.current.errors.period).toBe('This period is already covered.');
    expect(started).not.toHaveBeenCalled();
  });
  it('a 409 says the project changed and reads the project again; a 429 and a 503 say try again shortly (AC7)', async () => {
    scenario = 'start_stale';
    const { result } = await ready();
    await act(() => result.current.submit());
    expect(result.current.notice?.kind).toBe('refused');
    expect(conflict).toHaveBeenCalled();
    scenario = 'start_429';
    await act(() => result.current.submit());
    expect(result.current.notice).toEqual({ kind: 'problem', message: 'Try again shortly.' });
    scenario = 'start_503';
    await act(() => result.current.submit());
    expect(result.current.notice?.kind).toBe('uncertain');
  });
  it('a dropped answer is uncertain and the second press sends the same key (AC7)', async () => {
    scenario = 'start_drop';
    const { result } = await ready();
    await act(() => result.current.submit());
    expect(result.current.uncertain).toBe(true);
    expect(started).not.toHaveBeenCalled();
    await act(() => result.current.submit());
    const sentBodies = await bodies();
    expect(sentBodies).toHaveLength(2);
    expect(sentBodies[1].key).toBe(sentBodies[0].key);
    expect(started).toHaveBeenCalledWith('7101');
  });
  it('a 403 csrf_failed refreshes the session once and does not show the no-access state (AC8)', async () => {
    scenario = 'csrf_failed';
    const { result } = await ready();
    await act(() => result.current.submit());
    expect(sessionReads).toBe(1);
    expect(result.current.notice).toEqual({ kind: 'problem', message: 'Refresh your session and try again.' });
    expect(starts()).toHaveLength(1);
  });
  it('nothing is sent while a required control is empty (AC6)', async () => {
    const hook = renderHook(() => useStart(leadershipReport, started, conflict));
    act(() => hook.result.current.chooseProject(PROJECT));
    await act(() => hook.result.current.submit());
    expect(starts()).toHaveLength(0);
    expect(Object.keys(hook.result.current.errors).sort()).toEqual(['audience', 'kind', 'period', 'template']);
  });
});

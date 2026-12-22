// @vitest-environment jsdom
// F-115B: the hypercare write forms on the live work item against the live-shaped mock (mock/hypercare-record-live.mjs): log an
// observation, set the criteria, review the draft. One request per press, no automatic retry, a lost answer locks, a result is said only
// from the re-read, nothing is prefilled, and nothing is sent on load.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { hypercareCommands, metricsOf, observationHeld, observationInputs, emptyObservation, parseNumber, criteriaHeld, emptyCriteria, criteriaInputs, rowProblems, type CriteriaForm } from '@/features/hypercare/hypercareForms';
import type { Stability } from '@/features/hypercare/hypercareModel';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';
import { setWhen } from './controls';

// @ts-expect-error plain ESM module without type declarations
import { HYPERCARE_RECORD_PATH, hypercareRecordLive, resetHypercareRecordLive } from '../mock/hypercare-record-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/8901', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let persona = 'finance_lead';
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const posts = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && HYPERCARE_RECORD_PATH.test(new URL(r.url).pathname));
const sent = async () => Promise.all(posts().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));

beforeEach(() => {
  resetScopedWriteLocks();
  resetHypercareRecordLive();
  scenario = undefined;
  persona = 'finance_lead';
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    if (!HYPERCARE_RECORD_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const reply = hypercareRecordLive({ method: request.method.toLowerCase(), url, scenario: request.method === 'POST' ? scenario : undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona, rawBytes }) as [number | 'drop', unknown];
    if (reply[0] === 'drop') throw new TypeError('network');
    return json(reply[0], reply[1]);
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number, wait: RegExp | string = 'Criteria') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const text = () => document.body.textContent ?? '';
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const choose = (label: string | RegExp, option: string | RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

const fillObservation = (owner = 'Engineering', value = '1.5') => {
  choose('Who', owner);
  setWhen('Observed at', '2026-11-27T10:00');
  fireEvent.click(screen.getByRole('radio', { name: 'Yes' }));
  type(/^(Error rate|Uptime), percent$/, value);
  type('Reference', 'Dashboard export');
  choose(/^Proof/, /monitoring export, version 1/);
};

describe('who sees which form (AC3, AC7, AC20)', () => {
  it('8901: choosing an owner shows only that owner’s approved metric; nothing is preselected', async () => {
    await open(8901);
    expect(await screen.findByRole('heading', { name: 'Log an observation' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Set the criteria' })).toBeNull();
    expect((screen.getByRole('radio', { name: 'Yes' }) as HTMLInputElement).checked).toBe(false);
    expect((screen.getByRole('radio', { name: 'Not known' }) as HTMLInputElement).checked).toBe(false);
    expect(screen.queryByLabelText('Error rate, percent')).toBeNull();
    choose('Who', 'Engineering');
    expect(screen.getByLabelText('Error rate, percent')).toBeTruthy();
    expect(screen.queryByLabelText('Uptime, percent')).toBeNull();
    choose('Who', 'Infrastructure');
    expect(screen.getByLabelText('Uptime, percent')).toBeTruthy();
    expect(screen.queryByLabelText('Error rate, percent')).toBeNull();
    expect(text()).not.toMatch(/verify_sample|Log an issue|Record release/);
    expect(posts()).toEqual([]);
  });
  it('8902 offers only Infrastructure; 8903 still allows recording with optional proof; 8904 and 8905 draw no form', async () => {
    await open(8902);
    fireEvent.click(await screen.findByRole('combobox', { name: 'Who' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Infrastructure']);
    cleanup();
    await open(8903);
    expect(await screen.findByRole('heading', { name: 'Log an observation' })).toBeTruthy();
    expect(button('Record observation').disabled).toBe(true);
    cleanup();
    for (const id of [8904, 8905]) {
      await open(id, /Hypercare|Setup needed|Evaluating/);
      expect(screen.queryByRole('heading', { name: 'Log an observation' })).toBeNull();
      expect(screen.queryByRole('heading', { name: 'Set the criteria' })).toBeNull();
      cleanup();
    }
    expect(posts()).toEqual([]);
  });
  it('a viewer with no access sees the unavailable page and no form', async () => {
    persona = 'none';
    render(
      <ToastProvider>
        <LiveWorkItemView id="8901" tab="overview" />
      </ToastProvider>,
    );
    await waitFor(() => expect(text()).toMatch(/unavailable/i));
    expect(screen.queryByRole('heading', { name: 'Log an observation' })).toBeNull();
  });
});

describe('log an observation (AC4 to AC6, AC8)', () => {
  it('sends exactly the contract body once, then says it from the re-read and clears the form', async () => {
    await open(8901);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(text()).toContain('Observation recorded for Engineering.'));
    expect(await sent()).toEqual([
      {
        path: '/api/v1/work/8901/stability',
        body: {
          expected_revision: 8,
          case_revision: 41,
          configuration_id: 88,
          owner: 'Engineering',
          observed_at: new Date('2026-11-27T10:00').toISOString(),
          confirmed: true,
          reference: 'Dashboard export',
          evidence_id: 61,
          metrics: { error_rate: 1.5 },
        },
      },
    ]);
    expect((screen.getByLabelText('Reference') as HTMLInputElement).value).toBe('');
    // the page re-read and now shows the reading
    await waitFor(() => expect(text()).toContain('Recorded'));
  });
  it('Not known sends null, a typed 0 sends 0, and an empty row holds the button', async () => {
    await open(8901);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation('Engineering', '');
    expect(button('Record observation').disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: /Not known \(Error rate/ }));
    expect(button('Record observation').disabled).toBe(false);
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(posts().length).toBe(1));
    expect(((await sent())[0].body.metrics as Record<string, unknown>)).toEqual({ error_rate: null });
    await waitFor(() => expect(text()).toContain('Observation recorded for Engineering.'));
  });
  it('a stale rule (STALE_VERSION) shows the server words and clears only the metric values', async () => {
    scenario = 'w409stale';
    await open(8901);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(text()).toContain('Review the current stability rule before recording observations.'));
    expect((screen.getByLabelText('Error rate, percent') as HTMLInputElement).value).toBe('');
    expect((screen.getByLabelText('Reference') as HTMLInputElement).value).toBe('Dashboard export');
    expect(posts().length).toBe(1);
  });
  it('8912 and 8913: a missing revision holds the form with the version sentence and sends nothing', async () => {
    for (const id of [8912, 8913]) {
      await open(id);
      await screen.findByRole('heading', { name: 'Log an observation' });
      expect(button('Record observation').disabled).toBe(true);
      expect(text()).toContain('We don’t have this item’s current version yet. Reload and try again.');
      cleanup();
    }
    expect(posts()).toEqual([]);
  });
});

describe('uncertain effect (AC15)', () => {
  it('8910: the answer is lost, the re-read shows the record, so it is told as recorded', async () => {
    await open(8910);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(text()).toContain('Observation recorded for Engineering.'));
    expect(posts().length).toBe(1);
    expect(text()).not.toContain('We couldn’t confirm that this happened');
  });
  it('8911: the answer is lost and nothing ran, so the form locks and nothing is sent again', async () => {
    await open(8911);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(text()).toContain('We couldn’t confirm that this happened. Check the page before trying again.'));
    expect(button('Record observation').disabled).toBe(true);
    fireEvent.click(button('Record observation'));
    expect(posts().length).toBe(1);
  });
});

describe('errors send once and keep what was typed (AC14)', () => {
  const cases: [string, RegExp][] = [
    ['w403', /You can’t do this\./],
    ['w409', /This changed while you were working\./],
    ['w422', /The request was not accepted\./],
    ['w429', /Try again shortly\./],
    ['w503', /We couldn’t confirm that this happened\./],
    ['w500', /We couldn’t confirm that this happened\./],
    ['wdrop0', /We couldn’t confirm that this happened\./],
  ];
  for (const [name, expected] of cases) {
    it(`${name} on the observation: one request, the words, the entries stay`, async () => {
      scenario = name;
      await open(8909);
      await screen.findByRole('heading', { name: 'Log an observation' });
      fillObservation();
      fireEvent.click(button('Record observation'));
      await waitFor(() => expect(text()).toMatch(expected));
      expect(posts().length).toBe(1);
      expect((screen.getByLabelText('Reference') as HTMLInputElement).value).toBe('Dashboard export');
      expect(text()).not.toContain('Observation recorded');
    });
  }
  it('403 csrf_failed: one session refresh, "Press the button again.", one POST', async () => {
    scenario = 'w403csrf';
    await open(8909);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    fireEvent.click(button('Record observation'));
    await waitFor(() => expect(text()).toContain('Press the button again.'));
    expect(posts().length).toBe(1);
    expect(fetchStub.mock.calls.filter(([r]) => new URL(r.url).pathname === '/api/v1/session').length).toBeGreaterThan(0);
  });
});

describe('set the criteria and review the draft (AC9 to AC13)', () => {
  const fillCriteria = () => {
    type('Window length (hours)', '48');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Engineering' }));
    type('Key (metric 1)', 'error_rate');
    type('Unit (metric 1)', 'percent');
    choose('Owner (metric 1)', 'Engineering');
    choose('Rule (metric 1)', 'At most');
    type('Threshold (metric 1)', '2');
    choose('Policy decision', /policy decision, version 1/);
    setWhen('Effective from', '2026-12-01T09:00');
  };
  it('8906: nothing is prefilled, bad input shows its message, and the button stays off', async () => {
    await open(8906, 'Hypercare criteria are not set.');
    expect(await screen.findByRole('heading', { name: 'Set the criteria' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Log an observation' })).toBeNull();
    for (const label of ['Window length (hours)', 'Key (metric 1)', 'Unit (metric 1)', 'Threshold (metric 1)']) expect((screen.getByLabelText(label) as HTMLInputElement).value).toBe('');
    expect(text()).toContain('Counted in hours from the release');
    expect(text()).toContain('Financial controls stay independent');
    expect(button('Save the draft').disabled).toBe(true);
    type('Key (metric 1)', 'Bad Key');
    expect(text()).toContain('Use lower-case letters, digits and underscores, starting with a letter.');
    type('Window length (hours)', '90000');
    expect(text()).toContain('Enter a number of hours from 0 to 87600.');
    fireEvent.click(button('Add a metric'));
    expect(screen.getAllByText(/^Metric \d$/).length).toBe(2);
    fireEvent.click(button('Remove metric 2'));
    expect(button('Save the draft').disabled).toBe(true);
    expect(posts()).toEqual([]);
  });
  it('8908: no policy decision proof says so and holds the button', async () => {
    await open(8908, 'Hypercare criteria are not set.');
    expect(await screen.findByText('Add a policy decision to this project first.')).toBeTruthy();
    expect(button('Save the draft').disabled).toBe(true);
  });
  it('draft, validate, activate: the exact bodies, the dialog first, "now active" only from the re-read', async () => {
    await open(8906, 'Hypercare criteria are not set.');
    await screen.findByRole('heading', { name: 'Set the criteria' });
    fillCriteria();
    fireEvent.click(button('Save the draft'));
    await waitFor(() => expect(text()).toContain('Draft saved. It takes effect only after review.'));
    const first = (await sent())[0];
    expect(first.path).toBe('/api/v1/work/8906/stability/criteria');
    expect(Object.keys(first.body).sort()).toEqual(['case_revision', 'criteria', 'effective_from', 'evidence_id']);
    expect(first.body.case_revision).toBe(41);
    expect(first.body.evidence_id).toBe(71);
    expect(first.body.criteria).toEqual({
      clock: 'elapsed_hours_since_release',
      minimum_hours: 48,
      confirmation_owners: ['Engineering'],
      metrics: [{ key: 'error_rate', unit: 'percent', owner: 'Engineering', operator: 'lte', threshold: 2 }],
      financial_controls: 'independent',
    });
    expect(first.body.criteria).not.toHaveProperty('issue_clearance');
    // only the validate button is offered, never both and never revoke
    expect(button('Mark as validated')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /hypercare criteria/ })).toBeNull();
    expect(text()).not.toMatch(/Revoke/i);
    fireEvent.click(button('Mark as validated'));
    await waitFor(() => expect(text()).toContain('Validated. Waiting for activation.'));
    expect((await sent())[1]).toEqual({ path: `/api/v1/setup/00000000-0000-4000-8000-000000008906/policy-configurations/90/review`, body: { case_revision: 55, state_id: 301, transition: 'validated' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Make these the hypercare criteria' }));
    expect(posts().length).toBe(2);
    expect(screen.getByRole('alertdialog')).toBeTruthy();
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Go back' }));
    expect(posts().length).toBe(2);
    fireEvent.click(button('Make these the hypercare criteria'));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Make active' }));
    await waitFor(() => expect(text()).toContain('Criteria are now active.'));
    expect((await sent())[2].body).toEqual({ case_revision: 55, state_id: 302, transition: 'active' });
    expect(posts().length).toBe(3);
  });
  it('8914: activation answers 200 but the stability read keeps its old criteria, so it is not called active', async () => {
    await open(8914, 'Hypercare criteria are not set.');
    await screen.findByRole('heading', { name: 'Set the criteria' });
    fillCriteria();
    fireEvent.click(button('Save the draft'));
    fireEvent.click(await screen.findByRole('button', { name: 'Mark as validated' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Make these the hypercare criteria' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Make active' }));
    await waitFor(() => expect(text()).toContain('We couldn’t confirm the new state yet.'));
    expect(text()).not.toContain('Criteria are now active.');
  });
  it('8907: a viewer who cannot review sees "Waiting for a reviewer" and no review button', async () => {
    await open(8907, 'Hypercare criteria are not set.');
    await screen.findByRole('heading', { name: 'Set the criteria' });
    fillCriteria();
    fireEvent.click(button('Save the draft'));
    expect(await screen.findByText('Waiting for a reviewer')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Mark as validated|hypercare criteria/ })).toBeNull();
    expect(posts().length).toBe(1);
  });
  it('a failed criteria write sends once and keeps the entries', async () => {
    scenario = 'w422';
    await open(8909);
    await screen.findByRole('heading', { name: 'Set the criteria' });
    fillCriteria();
    fireEvent.click(button('Save the draft'));
    await waitFor(() => expect(text()).toContain('The request was not accepted.'));
    expect(posts().length).toBe(1);
    expect((screen.getByLabelText('Window length (hours)') as HTMLInputElement).value).toBe('48');
  });
  it('one request in flight at a time: a second press while one is running sends nothing', async () => {
    await open(8901);
    await screen.findByRole('heading', { name: 'Log an observation' });
    fillObservation();
    const press = button('Record observation');
    fireEvent.click(press);
    fireEvent.click(press);
    await waitFor(() => expect(text()).toContain('Observation recorded for Engineering.'));
    expect(posts().length).toBe(1);
  });
});

// ---- the form rules on their own (AC4, AC9, AC17) ----
const reading = (patch: Partial<Stability> = {}): Stability => {
  const [, body] = hypercareRecordLive({ method: 'get', url: new URL('http://mock/api/v1/work/8901/stability'), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, Stability];
  return { ...body, ...patch };
};
describe('hypercareForms', () => {
  it('parses only finite numbers; 0 is 0 and text is not a number', () => {
    expect(parseNumber('0')).toBe(0);
    expect(parseNumber(' -1.5 ')).toBe(-1.5);
    for (const bad of ['', ' ', 'abc', '1,5', 'Infinity', 'NaN', '1e999', '0x10']) expect(parseNumber(bad)).toBeNull();
  });
  it('an observation is held until every field is given; Not known or a typed 0 passes the metric', () => {
    const s = reading();
    const f = { ...emptyObservation(), owner: 'Engineering', observedAt: '2026-11-27T10:00', confirmed: 'unknown' as const, reference: 'x', proof: '61' };
    expect(observationHeld(s, f)).toMatch(/Enter Error rate/);
    expect(observationHeld(s, { ...f, readings: { error_rate: { value: '0', unknown: false } } })).toBeNull();
    expect(observationInputs(s, { ...f, readings: { error_rate: { value: '0', unknown: false } } })).toMatchObject({ confirmed: null, metrics: { error_rate: 0 } });
    expect(observationInputs(s, { ...f, readings: { error_rate: { value: '', unknown: true } } })).toMatchObject({ metrics: { error_rate: null } });
    expect(observationHeld(s, { ...f, confirmed: '', readings: { error_rate: { value: '0', unknown: false } } })).toMatch(/confirmed/);
    expect(observationHeld(s, { ...f, proof: '', readings: { error_rate: { value: '0', unknown: false } } })).toBeNull();
    expect(metricsOf(s, 'Engineering').map((m) => m.key)).toEqual(['error_rate']);
  });
  it('a missing revision holds both forms and the descriptors say why', () => {
    const s = reading({ expected_revision: null as unknown as number });
    expect(observationHeld(s, emptyObservation())).toMatch(/current version/);
    expect(hypercareCommands(s, { workId: 8912 })[0].disabledReason).toMatch(/current version/);
    expect(criteriaHeld(reading({ case_revision: null as unknown as number }), emptyCriteria())).toMatch(/current version/);
  });
  it('the descriptors carry exactly the contract tokens and no verify_sample or note', () => {
    const s = reading({ can_draft_criteria: true });
    const [observe, criteria] = hypercareCommands(s, { workId: 8901 });
    const body = observe.body({ owner: 'Engineering', metrics: {} });
    expect(Object.keys(body).sort()).toEqual(['case_revision', 'configuration_id', 'expected_revision', 'metrics', 'owner']);
    expect(Object.keys(criteria.body({ criteria: {} })).sort()).toEqual(['case_revision', 'criteria']);
  });
  it('criteria rules: key pattern, duplicate key for one owner, hours range, owners, owner not confirming', () => {
    const row = { key: 'a', unit: 'ms', owner: 'Engineering', operator: 'lte', threshold: '1' };
    const f: CriteriaForm = { ...emptyCriteria(), hours: '10', owners: ['Engineering'], metrics: [row, { ...row }], proof: '71', effectiveFrom: '2026-12-01T09:00' };
    expect(rowProblems(f)[1].key).toBe('Each metric needs its own name for this owner.');
    const s = reading({ can_draft_criteria: true, proofs: [{ id: 71, version: 1, kind: 'policy_decision' }] });
    expect(criteriaHeld(s, f)).toMatch(/Fix metric 2/);
    expect(criteriaHeld(s, { ...f, metrics: [row] })).toBeNull();
    for (const key of ['A', '1a', '_a', 'a-b', 'a b', 'a'.repeat(41), 'é']) expect(rowProblems({ ...f, metrics: [{ ...row, key }] })[0].key).toMatch(/lower-case/);
    for (const hours of ['-1', '87601', 'x', '']) expect(criteriaHeld(s, { ...f, metrics: [row], hours })).toMatch(/hours/);
    expect(criteriaHeld(s, { ...f, metrics: [row], owners: [] })).toMatch(/who confirms/i);
    expect(rowProblems({ ...f, metrics: [{ ...row, owner: 'Infrastructure' }] })[0].owner).toMatch(/not one of those/);
    expect(criteriaHeld(reading({ proofs: [{ id: 72, version: 1, kind: 'notes' }] }), { ...f, metrics: [row] })).toMatch(/policy decision/i);
    expect(criteriaInputs({ ...f, metrics: [row] }).criteria).not.toHaveProperty('issue_clearance');
  });
});

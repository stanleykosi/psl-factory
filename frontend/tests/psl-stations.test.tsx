// @vitest-environment jsdom
// 7 Dec 2026 (CON-SP-F, Live receipt): the shared station layout on the Costing line, every station, against the live-shaped mock.
// (the old top of this file:) the top of a work page on PSL's Costing line: PSL's own stations instead of the generic five steps and figures, one
// real next step for the reader with a button to its form, the current station's form first, and the engine's controls in a More menu
// that offers only what fits. Against the live-shaped mock (mock/psl-costing-live.mjs), whose reads are checked against the contract.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { panelFor, pslPageOf } from '@/features/costing/stationPage';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4720', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const reply = (path: string) => pslCostingLive({ method: 'get', url: new URL(path, 'http://m.local'), persona: 'finance_lead' }) as [number, unknown];

beforeEach(() => {
  resetScopedWriteLocks();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      if (!PSL_COSTING_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
      const [status, body] = pslCostingLive({ method: request.method.toLowerCase(), url, persona: 'finance_lead' }) as [number, unknown];
      return json(status, body);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (id: number) => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findByRole('region', { name: 'Stations' });
  await screen.findByLabelText('Receipt');
};
const blocks = () => [...document.querySelectorAll<HTMLElement>('.sl-block')];
const textOf = (el: Element | undefined) => el?.textContent ?? '';

describe('the station bar', () => {
  it('draws done blocks dark with a white divider between two dark neighbours, and a dark one otherwise', async () => {
    await open(4725);
    const b = blocks();
    expect(b).toHaveLength(9);
    expect(textOf(b[5])).toContain('Bid outcome');
    expect(textOf(b[5])).toContain('Skipped');
    expect(b[0].style.borderLeft).toBe('');
    expect(b[1].style.borderLeft).toBe('2px solid var(--on-strong)');
    expect(b[2].style.borderLeft).toBe('2px solid var(--on-strong)');
    expect(b[3].style.borderLeft).toBe('2px solid var(--ink)'); // the current block is not dark
    expect(b[4].style.borderLeft).toBe('2px solid var(--ink)');
    expect(b.slice(0, 3).every((x) => x.className.includes('sl-block--done'))).toBe(true);
  });
  it('says Your turn on the current station when it is the viewer’s turn', async () => {
    await open(4720);
    expect(blocks()[0].className).toContain('sl-block--you');
    expect(textOf(blocks()[0])).toContain('Your turn');
    expect(textOf(blocks()[1])).toContain('Not yet');
  });
  it('draws the current station orange when it is not the viewer’s turn, saying who has it (7 Dec 2026: never the pale blue block)', async () => {
    await open(4722);
    const current = blocks()[4];
    expect(current.className).toContain('sl-block--you');
    expect(textOf(current)).toContain('Approvals');
    expect(textOf(current)).toContain('With the PMO Lead');
    expect(document.querySelector('.sl-block--waiting')).toBeNull();
  });
  it('lets the reader look at another station, and the current one stays marked', async () => {
    await open(4725);
    fireEvent.click(within(blocks()[0]).getByRole('button'));
    await screen.findByRole('button', { name: 'Confirm scope' }); // a scope already drafted: no Ask Tola button (7 Dec 2026)
    expect(blocks()[3].querySelector('[aria-current="step"]')).toBeTruthy();
  });
});

describe('the header', () => {
  it('has Overview and History tabs and one three-dot More actions button holding Cancel and the background controls', async () => {
    await open(4720);
    expect(screen.getByRole('tab', { name: 'Overview' })).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'History' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'More actions' })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    expect(await screen.findByRole('menuitem', { name: 'Pause background work' })).toBeTruthy();
    expect(screen.getByRole('menuitem', { name: 'Cancel' })).toBeTruthy();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Cancel' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Cancel this work?' });
    expect(within(dialog).getByRole('button', { name: 'Cancel this work' })).toBeTruthy();
  });
  it('while paused it offers Resume and Continue, not Pause', async () => {
    await open(4723);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    expect(await screen.findByRole('menuitem', { name: 'Resume' })).toBeTruthy();
    expect(screen.getByRole('menuitem', { name: 'Continue background work' })).toBeTruthy();
    expect(screen.queryByRole('menuitem', { name: 'Pause background work' })).toBeNull();
  });
  it('a reader with no action is told who it waits for, with no jump button', async () => {
    await open(4722);
    expect(textOf(blocks()[4])).toContain('With the PMO Lead');
    expect(screen.getByText('WAITING', { selector: '.work-state' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Go to/ })).toBeNull();
  });
});

describe('Scope', () => {
  it('holds the primary action with its reason while the station is incomplete', async () => {
    await open(4720);
    const confirm = screen.getByRole('button', { name: 'Confirm scope' });
    expect(confirm.hasAttribute('disabled')).toBe(true);
    expect(within(screen.getByLabelText('Receipt')).getByText('Add at least one design or development deliverable.')).toBeTruthy();
    expect(confirm.getAttribute('aria-describedby')).toBeTruthy();
  });
  it('adds a line from the header plus or a group’s own Add a line, both opening the same empty focused row', async () => {
    await open(4720);
    expect(screen.getAllByRole('button', { name: /^Add a line to / })).toHaveLength(4);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line' })); // the header icon: the last touched group, Core modules
    const field = screen.getByLabelText('Core modules, row 1') as HTMLInputElement;
    expect(document.activeElement).toBe(field);
    fireEvent.click(screen.getByRole('button', { name: 'Add a line to Design deliverables' }));
    expect(screen.getByLabelText('Design deliverables, row 1')).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).getByText('Core modules').nextSibling?.textContent).toBe('1');
  });
});

describe('Estimates', () => {
  it('updates the receipt as a row changes and says what it saves against Tola’s numbers', async () => {
    await open(4723);
    fireEvent.click(screen.getByRole('button', { name: /Ask Tola to propose the estimate/ }));
    const receipt = () => within(screen.getByLabelText('Receipt'));
    await waitFor(() => expect(receipt().getByText('₦22,490,000')).toBeTruthy());
    expect(receipt().getByText('263')).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: 'Fewer people' })[2]); // Developer: 2 to 1
    await waitFor(() => expect(receipt().getByText('₦18,490,000')).toBeTruthy());
    expect(receipt().getAllByText('₦22,490,000').length).toBeGreaterThan(0); // Tola had, struck through
    expect(receipt().getByText('−₦4,000,000')).toBeTruthy();
    expect(receipt().getByText('263')).toBeTruthy();
    expect(screen.getByText('Changed')).toBeTruthy();
    expect(screen.getByText('was 2 × 40')).toBeTruthy();
  });
  it('keeps the confirmation disabled, with its reason, until the running costs are entered', async () => {
    await open(4723);
    fireEvent.click(screen.getByRole('button', { name: /Ask Tola to propose the estimate/ }));
    await screen.findByText(/Changed|Team cost/);
    await waitFor(() => expect(within(screen.getByLabelText('Receipt')).getByText(/enter 0 if there is none/)).toBeTruthy());
    expect(screen.getByRole('button', { name: /Confirm estimate/ }).hasAttribute('disabled')).toBe(true);
  });
});

describe('the other stations', () => {
  it('Costing is automatic: the working and the three prices, nothing to press', async () => {
    await open(4724);
    expect(screen.getByText('How the cost was worked out')).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).getByText('₦27,946,800')).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).queryAllByRole('button', { name: /Save|Confirm|Record|Approve|Send|Prepare/ })).toHaveLength(0);
  });
  it('Price and billing split shows the three prices and the split that adds to 100%', async () => {
    await open(4725);
    expect(await screen.findByLabelText('Prices from the costing rule')).toBeTruthy();
    // the confirmed milestones are the default stages; the PM sets each %
    ['30', '40', '30'].forEach((v, n) => fireEvent.change(screen.getByRole('textbox', { name: `Stage ${n + 1} percent` }), { target: { value: v } }));
    expect(within(screen.getByLabelText('Receipt')).getByText('✓ Adds to 100%')).toBeTruthy();
    expect(screen.getByText('₦11,178,720')).toBeTruthy();
  });
  it('Bid outcome shows the approved price', async () => {
    await open(4726);
    expect(within(screen.getByLabelText('Receipt')).getByText('₦27,946,800')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Prepare the bid price/ })).toBeTruthy();
  });
  it('Approvals: the approver decides from the receipt, with what is being approved beside it', async () => {
    await open(4721);
    expect(await screen.findByLabelText('What is being approved')).toBeTruthy();
    const receipt = within(screen.getByLabelText('Receipt'));
    expect(receipt.getByRole('button', { name: 'Approve: PMO Lead approval' }).hasAttribute('disabled')).toBe(true);
    expect(receipt.getAllByText('Write a note first.').length).toBeGreaterThan(0);
  });
  it('SOW has Download PDF', async () => {
    await open(4727);
    const link = screen.getByRole('link', { name: 'Download PDF' });
    expect(link.getAttribute('href')).toBe('/api/v1/work/4727/sow/pdf');
  });
  it('SOW review has Download PDF and the review buttons', async () => {
    await open(4728);
    expect(screen.getByRole('link', { name: 'Download PDF' }).getAttribute('href')).toBe('/api/v1/work/4728/sow/pdf');
    expect(screen.getByRole('button', { name: 'Approve: SOW review' })).toBeTruthy();
  });
  it('Client signs shows what was sent, with Download PDF, and no button that records anything', async () => {
    await open(4729);
    expect(screen.getByRole('link', { name: 'Download PDF' })).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).queryAllByRole('button', { name: /Save|Confirm|Record|Approve|Send|Prepare/ })).toHaveLength(0);
  });
});

describe('the pure pieces', () => {
  it('a page that is not in PSL’s layout keeps the generic top', () => {
    expect(pslPageOf({ psl_layout: false, stations: [], current_station: null, next_step: null })).toBeNull();
    expect(pslPageOf(undefined)).toBeNull();
    const page = pslPageOf(reply('/api/v1/work/4721/sow')[1]);
    expect(page && panelFor(page)).toBe('commercial-decisions');
    expect(page && panelFor(page, 'scope')).toBe('sow');
  });
});

describe('the mock and the contract agree', () => {
  const spec = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, object>> };
  const ajv = new Ajv2020({ allErrors: true, strict: false });
  addFormats(ajv);
  ajv.addSchema({ $id: 'spec', ...spec });
  const schemaOf = (path: string) => `spec#/paths/${path.replaceAll('/', '~1')}/get/responses/200/content/application~1json/schema`;
  it.each([
    ['/api/v1/work/{work_id}', ''],
    ['/api/v1/work/{work_id}/sow', '/sow'],
    ['/api/v1/work/{work_id}/commercial-decisions', '/commercial-decisions'],
    ['/api/v1/work/{work_id}/project-rates', '/project-rates'],
    ['/api/v1/work/{work_id}/proposal-discount', '/proposal-discount'],
  ])('%s', (path, part) => {
    for (const id of [4720, 4721, 4722, 4723, 4724, 4725, 4726, 4727, 4728, 4729, 4730, 4731]) {
      const [status, body] = reply(`/api/v1/work/${id}${part}`);
      expect(status).toBe(200);
      const validate = ajv.getSchema(schemaOf(path))!;
      expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
    }
  });
});

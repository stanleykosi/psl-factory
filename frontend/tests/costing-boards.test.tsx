// @vitest-environment jsdom
// 7 Dec 2026: the design engineer's review of the live Costing line (PR #266/#267). Each check is one thing they found: Why? opens directly under
// its own row; the running costs are one aligned strip; every ₦ box groups thousands as you type without moving the caret; milestones are in
// weeks and a billing stage picks one; the live page draws no other cards (the item's blocker and the client's response panel the live API
// serves); no waiting words after Confirm; the Costing station says what it is doing or waiting for. Against the live-shaped mock.
import { readFileSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { caretAfter, groupMoney, plainMoney } from '@/features/costing/moneyInput';
import { MoneyBox } from '@/features/costing/StationRows';
import { costingState } from '@/features/costing/StationsAfter';
import { currentText } from '@/features/costing/stationPage';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';
import { estimatesHeld, splitHeld, type SowRead } from '@/features/costing/sow';

// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/4731', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kemi Adebayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
const RESPONSE_DESK = { case_revision: 89, current_revision_id: 2, can_record: false, receipts: [], owned_files: [], witness: null, witness_files: [], parties: [], responses: [], packet: null, signature_proofs: [], requirements: [], adoption: null };
let posts: string[] = [];
let slowPost: Promise<void> | null = null;
let alterRead: ((body: Record<string, unknown>) => Record<string, unknown>) | null = null;

beforeEach(() => {
  posts = [];
  slowPost = null;
  alterRead = null;
  resetScopedWriteLocks();
  setCsrfToken('t');
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (url.pathname === '/api/v1/me') return json(200, me);
      if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
      if (url.pathname.endsWith('/commercial-response')) return json(200, RESPONSE_DESK);
      if (!PSL_COSTING_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
      if (request.method === 'POST' && url.pathname.endsWith('/sow')) {
        posts.push(url.pathname);
        if (slowPost) await slowPost;
        return json(201, { case_revision: 90, record_ids: [1] });
      }
      const [status, body] = pslCostingLive({ method: request.method.toLowerCase(), url, persona: 'pm' }) as [number, unknown];
      return json(status, alterRead && url.pathname.endsWith('/sow') && 'roles' in (body as object) ? alterRead(body as Record<string, unknown>) : body);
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

describe('Why? on an estimate row', () => {
  it('opens a full-width row directly under its own role row, with Tola’s reason and the effect of the change', async () => {
    await open(4731);
    const roles = await screen.findByRole('list', { name: 'Roles' });
    await waitFor(() => expect(within(roles).getAllByRole('button', { name: 'Why?' }).length).toBe(7));
    const days = within(roles).getAllByRole('textbox', { name: 'Days each' })[2];
    fireEvent.change(days, { target: { value: '60' } });
    fireEvent.click(within(roles).getAllByRole('button', { name: 'Why?' })[2]);
    const rows = [...roles.children];
    const developer = rows.findIndex((li) => li.textContent?.includes('Developer') && !li.textContent.includes('Senior'));
    const why = rows[developer + 1];
    expect(why.className).toBe('sl-whyrow'); // its own row, the next one in the table, not beside the role
    expect(why.textContent).toContain('Tola · why 2 × 40?');
    expect(why.textContent).toContain('Two developers so the driver app and the dashboard are built in parallel');
    expect(why.textContent).toMatch(/You changed it to 2 × 60: \+40 team days/);
    // nothing about it is drawn in the receipt or the reference drawer
    expect(within(screen.getByLabelText('Receipt')).queryByText(/why 2 × 40/)).toBeNull();
    expect(document.querySelector('.sl-drawer')?.textContent ?? '').not.toContain('why 2 × 40');
  });
  it('opens under the row even for a row Tola gave no reason, and says so', async () => {
    await open(4731);
    const roles = await screen.findByRole('list', { name: 'Roles' });
    fireEvent.click(within(roles).getByRole('button', { name: 'Remove Developer' })); // all seven roles are used, so one goes to make room
    fireEvent.click(within(roles).getByRole('button', { name: 'Add a role' }));
    const buttons = within(roles).getAllByRole('button', { name: 'Why?' });
    fireEvent.click(buttons[buttons.length - 1]);
    const rows = [...roles.children];
    const at = rows.findIndex((li) => li.className === 'sl-whyrow');
    expect(rows[at - 1].textContent).toContain('Choose a role');
    expect(rows[at].textContent).toContain('No reason was given for this row.');
  });
});

describe('the running costs', () => {
  it('are one strip of rows, each a label and a ₦ box, with the ones at 0 folded behind one line', async () => {
    await open(4731);
    const strip = await screen.findByRole('group', { name: 'Running costs' });
    expect(within(strip).getByText('Running costs · others are 0')).toBeTruthy();
    expect(within(strip).getByText('Tola’s amounts')).toBeTruthy();
    const rows = strip.querySelectorAll('.sl-cost');
    expect([...rows].map((r) => r.querySelector('.sl-cost__label')?.textContent)).toEqual(['Cloud hosting', 'SMS/WhatsApp']);
    expect([...rows].every((r) => r.querySelector('.st-money input') && r.querySelector('.st-money .psl-affix')?.textContent === '₦')).toBe(true);
    expect((within(strip).getByRole('textbox', { name: /Cloud hosting/ }) as HTMLInputElement).value).toBe('250,000');
    fireEvent.click(within(strip).getByRole('button', { name: 'Show the 2 costs at ₦0' }));
    expect(strip.querySelectorAll('.sl-cost')).toHaveLength(4);
  });
});

describe('a ₦ amount box', () => {
  it('groups thousands as you type and keeps the plain number', () => {
    expect(groupMoney(plainMoney('150000'))).toBe('150,000');
    expect(groupMoney(plainMoney('1,50a0000.505'))).toBe('1,500,000.50');
    expect(plainMoney('₦ 2,500,000')).toBe('2500000');
    expect(caretAfter('1,505,000', 4)).toBe(5);
  });
  it('keeps the caret after the digit typed in the middle of an amount', async () => {
    const sent: string[] = [];
    function Box() {
      const [v, setV] = useState('150000');
      return <MoneyBox label="Cloud hosting" value={v} onChange={(x) => { sent.push(x); setV(x); }} />;
    }
    render(<Box />);
    const el = screen.getByRole('textbox', { name: 'Cloud hosting' }) as HTMLInputElement;
    expect(el.value).toBe('150,000');
    el.focus();
    // the person puts the caret after "150" and types 5: "1505,000" with the caret after the 5
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, '1505,000');
    el.setSelectionRange(4, 4);
    await act(async () => {
      fireEvent.input(el);
    });
    expect(el.value).toBe('1,505,000');
    expect(sent.at(-1)).toBe('1505000'); // what is kept and sent stays plain
    expect(el.selectionStart).toBe(5); // after the 5, not at the end
  });
  it('is used for the running costs (no other ₦ input on the Estimates page is plain)', async () => {
    await open(4731);
    const strip = await screen.findByRole('group', { name: 'Running costs' });
    fireEvent.click(within(strip).getByRole('button', { name: /Show the 2 costs/ }));
    const boxes = within(strip).getAllByRole('textbox');
    expect(boxes.every((b) => b.closest('.st-money') && b.getAttribute('inputmode') === 'decimal')).toBe(true);
  });
});

describe('milestones and the billing split', () => {
  it('keeps milestones as a name and its weeks, with where the payment is set', async () => {
    await open(4731);
    const ms = await screen.findByRole('group', { name: 'Milestones' });
    expect((within(ms).getByRole('textbox', { name: 'Milestone 2' }) as HTMLInputElement).value).toBe('Build');
    expect((within(ms).getByRole('textbox', { name: 'Milestone 2, start week' }) as HTMLInputElement).value).toBe('3');
    expect((within(ms).getByRole('textbox', { name: 'Milestone 2, end week' }) as HTMLInputElement).value).toBe('10');
    expect(within(ms).getByText('Payment per milestone is set at Price & billing split.')).toBeTruthy();
  });
  it('starts from Tola’s suggested billing stages with every share left for the PM (PSL to confirm), and the % and amount add to 100%', async () => {
    await open(4725);
    const stages = await screen.findByRole('list', { name: 'Billing stages' });
    const name = (n: number) => (within(stages).getByRole('textbox', { name: `Billing stage ${n}: name` }) as HTMLInputElement).value;
    const when = (n: number) => (within(stages).getByRole('textbox', { name: `Billing stage ${n}: when it is billed` }) as HTMLInputElement).value;
    expect([1, 2, 3, 4].map(name)).toEqual(['Contract signed', 'UAT passed', 'Pilot live', 'Full rollout']);
    expect([1, 2, 3, 4].map(when)).toEqual(['SOW signed', 'UAT passed', 'Pilot live', 'Go-live / Full rollout']);
    // Tola never invents a share: there is no PSL billing template, so each says PSL to confirm and the button is held
    expect(within(stages).getAllByText('Share: PSL to confirm')).toHaveLength(4);
    expect(screen.getAllByText('Enter each stage’s share (PSL to confirm).').length).toBeGreaterThan(0);
    ['20', '20', '30', '30'].forEach((v, n) => fireEvent.change(within(stages).getByRole('textbox', { name: `Stage ${n + 1} percent` }), { target: { value: v } }));
    expect(within(stages).queryByText('Share: PSL to confirm')).toBeNull();
    expect(within(stages).getAllByText('₦8,384,040')).toHaveLength(2); // 30% of ₦27,946,800, twice
    expect(screen.getAllByText('✓ Adds to 100%').length).toBeGreaterThan(0);
  });
  it('rows follow the row rules: Why? then × last; × removes the stage, and the total refuses anything but 100%', async () => {
    await open(4725);
    const stages = await screen.findByRole('list', { name: 'Billing stages' });
    const first = within(stages).getByRole('textbox', { name: 'Billing stage 1: name' }).closest('li')!;
    expect(first.lastElementChild?.getAttribute('aria-label')).toBe('Remove stage 1');
    expect(first.lastElementChild?.previousElementSibling?.textContent).toBe('Why?');
    fireEvent.click(within(first).getByRole('button', { name: 'Why?' }));
    expect(screen.getByText(/there is no PSL billing template yet, so the PM types it/)).toBeTruthy();
    fireEvent.click(within(first).getByRole('button', { name: 'Remove stage 1' }));
    expect(within(stages).queryByRole('textbox', { name: 'Billing stage 4: name' })).toBeNull();
    ['50', '30', '10'].forEach((v, n) => fireEvent.change(within(stages).getByRole('textbox', { name: `Stage ${n + 1} percent` }), { target: { value: v } }));
    expect(screen.getAllByText('Adds up to 90% (must be 100%).').length).toBeGreaterThan(0);
    expect(splitHeld([{ name: 'A', percent: '50', trigger: 'x' }, { name: 'B', percent: '40', trigger: 'y' }])).toBe('Adds up to 90% (must be 100%).');
    expect(splitHeld([{ name: 'A', percent: '', trigger: 'x' }])).toBe('Enter each stage’s share (PSL to confirm).');
    expect(splitHeld([{ name: 'A', percent: '50', trigger: 'x' }, { name: 'B', percent: '50', trigger: 'y' }])).toBeNull();
  });
});

describe('the role rows of Estimates', () => {
  const rolesOf = async () => within(await screen.findByRole('list', { name: 'Roles' }));
  const receipt = () => within(screen.getByLabelText('Receipt'));
  it('disables Add a role, with the reason, when every role is already a row', async () => {
    await open(4731);
    const roles = await rolesOf();
    await waitFor(() => expect(roles.getAllByRole('button', { name: 'Why?' }).length).toBe(7));
    expect((roles.getByRole('button', { name: 'Add a role' }) as HTMLButtonElement).disabled).toBe(true);
    expect(roles.getByText('Every role on the costing rule is already here.')).toBeTruthy();
  });
  it('removes a row with its ×, updates the receipt, counts it as a change and offers the role in the picker again', async () => {
    await open(4731);
    const roles = await rolesOf();
    await waitFor(() => expect(roles.getAllByRole('button', { name: 'Why?' }).length).toBe(7));
    const before = receipt().getByText(/^Team days|Team days/).parentElement?.textContent;
    fireEvent.click(roles.getByRole('button', { name: 'Remove Senior Developer' }));
    expect(roles.queryByRole('button', { name: 'Remove Senior Developer' })).toBeNull();
    expect(receipt().getByText(/Team days/).parentElement?.textContent).not.toBe(before);
    expect(screen.getByText('1 LINE CHANGED')).toBeTruthy();
    fireEvent.click(roles.getByRole('button', { name: 'Add a role' }));
    const picker = roles.getByRole('combobox', { name: 'Role 7' }) as HTMLSelectElement | HTMLElement;
    fireEvent.click(picker);
    const offered = [...document.querySelectorAll('[role="option"], option')].map((o) => o.textContent);
    expect(offered).toContain('Senior Developer');
    expect(offered).not.toContain('Developer ');
    expect(offered).toHaveLength(1); // only the removed role is left to pick
  });
  it('brings the removed role back with Back to all of Tola’s numbers', async () => {
    await open(4731);
    const roles = await rolesOf();
    await waitFor(() => expect(roles.getAllByRole('button', { name: 'Why?' }).length).toBe(7));
    fireEvent.click(roles.getByRole('button', { name: 'Remove Senior Developer' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back to all of Tola’s numbers' }));
    expect(roles.getByRole('button', { name: 'Remove Senior Developer' })).toBeTruthy();
    expect(screen.queryByText('1 LINE CHANGED')).toBeNull();
  });
  it('shows the station’s plain reason, never role keys, when the costing rule cannot be read', async () => {
    const reason = 'Set up the costing rule first; the estimates are days per role of PSL’s rate card.';
    alterRead = (body) => ({ ...body, roles: [], roles_problem: reason });
    await open(4731);
    await screen.findByText(reason);
    expect(screen.queryByRole('list', { name: 'Roles' })).toBeNull();
    const page = document.body.textContent ?? '';
    for (const key of ['pm_ba', 'senior_developer', 'infrastructure']) expect(page).not.toContain(key);
  });
  it('holds the confirmation if a role is ever twice', () => {
    const row = { role_key: 'developer', people: '1', days_each: '10', reason: '', proposed_by: 'person' as const };
    expect(estimatesHeld({ roles: [row, row], running_costs: {}, milestones: [], milestones_drafted_by_agent: false })).toBe('Enter each role once.');
  });
});

describe('the receipt panel', () => {
  const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
  const rule = css.split('\n').find((l) => l.startsWith('.sl-receipt {')) ?? '';
  it('is as tall as its own content and stays in view while the work scrolls', () => {
    expect(rule).toContain('align-self: start');
    expect(rule).not.toContain('stretch');
    expect(rule).toContain('position: sticky');
    expect(rule).toContain('overflow-y: auto'); // taller than the screen, it scrolls inside itself
    expect(css).toMatch(/\.sl-receipt__body \{[^}]*flex: 0 0 auto/); // the button sits right under the content
  });
});

describe('the live page of the Costing line', () => {
  it('is the header, the station bar, the work and the receipt: no blocker, decisions, agent, next-step or response cards', async () => {
    await open(4732); // as live work 3: a blocker on the item and the client's response panel
    await waitFor(() => expect(document.querySelectorAll('.sl')).toHaveLength(1));
    const column = document.querySelector('.work-column')!;
    const onPage = [...column.children].filter((el) => !el.matches('.sl-drawer') && !el.closest('.sl-drawer'));
    const visible = onPage.filter((el) => !(el as HTMLElement).hidden);
    expect(visible.map((el) => el.tagName.toLowerCase() + (el.className ? `.${el.className.split(' ')[0]}` : ''))).toEqual(['section', 'div.wr-actions']);
    expect(screen.queryByText(/Why it is stuck/)).toBeNull();
    expect(screen.queryByText('Decisions waiting')).toBeNull();
    // the agent and the observation are behind Reference (the closed drawer), never on the page
    const agent = screen.queryByLabelText('Agent at work');
    if (agent) expect(agent.closest('.sl-drawer')).not.toBeNull();
    expect(document.querySelectorAll('.work-panel:not(.sl-drawer .work-panel)')).toHaveLength(0);
    expect(document.querySelectorAll('.psl-callout:not(.sl-drawer .psl-callout)')).toHaveLength(0);
  });
  it('draws the current station orange in every state, with the board’s words', async () => {
    await open(4732);
    const current = document.querySelectorAll('.sl-block')[2];
    expect(current.className).toContain('sl-block--you');
    expect(current.textContent).toContain('Waiting');
    expect(document.querySelectorAll('.sl-block--waiting')).toHaveLength(0);
  });
});

describe('after Confirm estimate', () => {
  it('shows only the button’s loader while it saves, and no waiting words afterwards', async () => {
    await open(4731);
    let release = () => undefined as void;
    slowPost = new Promise<void>((r) => {
      release = r;
    });
    const confirm = await screen.findByRole('button', { name: 'Confirm estimate' });
    await waitFor(() => expect((confirm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(confirm);
    await waitFor(() => expect(posts).toHaveLength(1));
    const receipt = screen.getByLabelText('Receipt');
    expect(receipt.textContent).not.toMatch(/Working…|Waiting/);
    expect(receipt.querySelector('.sl-receipt__reason')).toBeNull();
    await act(async () => {
      release();
    });
    await waitFor(() => expect(screen.queryByText('Saving…')).toBeNull());
    expect(document.body.textContent).not.toMatch(/This item is now|Working…/);
  });
});

describe('the Costing station', () => {
  const base = { current_station: 'costing', next_step: { text: '', for_you: false, target: null, button: null } } as unknown as SowRead;
  const at = (text: string) => ({ ...base, next_step: { ...base.next_step!, text } }) as SowRead;
  it('says it is calculating, what blocks it and who acts, or that it is done: never a bare Waiting', () => {
    expect(costingState(at('Calculating the cost from PSL’s costing rule. Nothing is needed from you now.'), false).kind).toBe('calculating');
    const blocked = costingState(at('Waiting for the PMO Lead and Finance to confirm PSL’s costing rule (Setup, Costing rule).'), false);
    expect(blocked).toEqual({ kind: 'blocked', text: 'Waiting for the PMO Lead and Finance to confirm PSL’s costing rule (Setup, Costing rule).' });
    expect(costingState(at('anything'), true).kind).toBe('done');
    expect(currentText({ stations: [], current: 'costing', next: at('Calculating the cost…').next_step!, closed: false })).toBe('Calculating');
  });
  it('shows live work 3’s reason in the receipt and the calculating state', async () => {
    await open(4732);
    const receipt = screen.getByLabelText('Receipt');
    await waitFor(() => expect(within(receipt).getByRole('status').textContent).toBe(
      'Waiting for the delivery plan, the engineering estimate and the security estimate on this line’s commercial inputs. The PM adds them; the cost is calculated as soon as they are in.',
    ));
    expect(screen.getByText('AUTOMATIC · WAITING', { selector: '.work-state' })).toBeTruthy();
    cleanup();
    await open(4733);
    await waitFor(() => expect(within(screen.getByLabelText('Receipt')).getByRole('status').textContent).toBe('Calculating · usually takes about a minute'));
    expect(screen.getByText('Calculating the cost from PSL’s costing rule. Nothing is needed from you now.')).toBeTruthy();
    expect(screen.getByLabelText('Calculating the cost').tagName).toBe('PROGRESS');
    expect(document.querySelectorAll('.sl-block')[2].textContent).toContain('Calculating');
  });
});

describe('the Setup costing rule daily rates', () => {
  it('use the same grouping box (no plain ₦ input left)', async () => {
    const { readFileSync } = await import('node:fs');
    const source = readFileSync(`${process.cwd()}/src/features/setup/costing/CostingRuleView.tsx`, 'utf8');
    expect(source).toContain('useMoneyInput(role.rate, onRate)');
    expect(source).not.toContain('onChange={(e) => onRate(e.target.value)}');
  });
});

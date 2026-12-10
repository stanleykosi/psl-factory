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
import { respondedAt } from '@/features/costing/ClientSignsStation';
import { panelFor, pslPageOf } from '@/features/costing/stationPage';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { PSL_COSTING_PATH, pslCostingLive } from '../mock/psl-costing-live.mjs';
// @ts-expect-error plain ESM module without type declarations
import { COMMERCIAL_PATH, commercialLive, resetCommercialLive } from '../mock/commercial-live.mjs';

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
      if (COMMERCIAL_PATH.test(url.pathname) && url.pathname.includes('/projects/')) {
        const rawBytes = request.method === 'POST' ? new Uint8Array(await request.arrayBuffer()) : undefined;
        const [status, body] = commercialLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: true, persona: 'finance_lead', rawBytes }) as [number, unknown];
        return json(status, body);
      }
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
    // 7 Dec 2026: the viewed dark tile is marked by the white inner border rule (data-viewing), the current one is not
    expect(blocks()[0].dataset.viewing).toBe('true');
    expect(blocks()[3].dataset.viewing).toBeUndefined();
    const css = readFileSync(join(__dirname, '../src/features/work-item/live/station-layout.css'), 'utf8');
    expect(css).toContain('.sl-block--done[data-viewing="true"] .sl-block__btn, .sl-block--you[data-viewing="true"] .sl-block__btn { box-shadow: inset 0 0 0 2px var(--on-strong); }');
    expect(css).not.toMatch(/data-viewing="true"\] \.sl-block__btn \{ box-shadow: inset 0 -4px/);
  });
});

describe('while the page loads (7 Dec 2026)', () => {
  // the item serves a tracking read whose line says Estimates, the client's response panel answers at once and the SOW read is still out
  const hold = () => {
    const base = fetch as unknown as (r: Request) => Promise<Response>;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (request: Request) => {
        const url = new URL(request.url);
        if (url.pathname === '/api/v1/work/4726') {
          const body = await (await base(request)).json();
          return json(200, { ...body, tracking_url: '/api/v1/work/4726/tracking' });
        }
        if (url.pathname === '/api/v1/work/4726/tracking') {
          return json(200, {
            started_by: 'Ada Obi', started_at: '2026-12-05T09:00:00Z', last_activity: null, stations: [], facts: [],
            line: { stations: [{ key: 'scope', label: 'Scope', status: 'done' }, { key: 'estimates', label: 'Estimates', status: 'current' }], current_station: 'estimates', next_step: { text: 'Ask Tola', for_you: true, target: null, button: null }, closed: false },
          });
        }
        if (url.pathname.endsWith('/commercial-response')) {
          return json(200, { expected_revision: 1, case_revision: 1, items: [], proofs: [] });
        }
        if (url.pathname === '/api/v1/work/4726/sow') return new Promise<Response>(() => undefined);
        return base(request);
      }),
    );
  };
  it('never draws a guessed current station or the old cards: a neutral bar and the two columns’ shapes stand in', async () => {
    hold();
    render(
      <ToastProvider>
        <LiveWorkItemView id="4726" tab="overview" />
      </ToastProvider>,
    );
    await waitFor(() => expect(document.querySelector('.cmp-pagegate__body .cmp-stationskel')).toBeTruthy());
    await new Promise((r) => setTimeout(r, 300));
    const body = document.querySelector('.cmp-pagegate__body')!;
    expect(body.querySelector('.cmp-stationskel__work')).toBeTruthy();
    expect(body.querySelector('.cmp-stationskel__receipt')).toBeTruthy();
    expect(body.querySelectorAll('.cmp-pageskel__stations .psl-skel')).toHaveLength(9);
    expect(body.textContent).not.toContain('Estimates');
    expect(body.textContent).not.toContain('Your turn');
    const page = body.cloneNode(true) as HTMLElement;
    page.querySelector('.sl-drawer')?.remove();   // the Reference drawer (closed) holds the line's records, not the page
    expect(page.textContent).not.toMatch(/What is to be signed|The client’s response|Proof files on file/);
    expect(body.querySelector('.cmp-skeleton')).toBeNull();               // no grey skeleton cards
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
  it('a row carries no source text of its own: its sources open in its Why?, under the row (7 Dec 2026)', async () => {
    await open(4730);
    const work = screen.getByLabelText('Scope');
    expect(work.querySelector('.sl-row .sl-source__chip')).toBeNull();
    expect(within(work).queryByText('Source')).toBeNull();
    fireEvent.click(within(work).getAllByRole('button', { name: 'Why?' })[0]);
    expect(within(work).getByText('Sources: RFP §3 · RFP §4')).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).getByText('Sources used')).toBeTruthy();
  });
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
    expect(await screen.findByRole('group', { name: 'Price · choose one' })).toBeTruthy();
    // Tola's suggested stages are the default (four, with no share); the PM sets each %
    ['20', '20', '40', '20'].forEach((v, n) => fireEvent.change(screen.getByRole('textbox', { name: `Stage ${n + 1} percent` }), { target: { value: v } }));
    expect(within(screen.getByLabelText('Receipt')).getByText('✓ Adds to 100%')).toBeTruthy();
    expect(screen.getByText('₦11,178,720')).toBeTruthy();
  });
  it('Price: the PM chooses Standard, Baseline or Floor; the split and the receipt follow the chosen price', async () => {
    await open(4725);
    const radios = await screen.findAllByRole('radio');
    expect(radios.map((r) => (r as HTMLInputElement).value)).toEqual(['standard', 'baseline', 'floor']);
    expect((radios[0] as HTMLInputElement).checked).toBe(true);
    const receipt = within(screen.getByLabelText('Receipt'));
    expect(receipt.getByText('Chosen price · Standard')).toBeTruthy();
    fireEvent.click(radios[1]);
    expect(receipt.getByText('Chosen price · Baseline')).toBeTruthy();
    expect(receipt.getByText('₦26,782,350')).toBeTruthy();
    expect(receipt.getByText('Margin · 15% on cost')).toBeTruthy();
    expect(receipt.getByText('₦3,493,350')).toBeTruthy();
    expect(screen.getByText('of ₦26,782,350')).toBeTruthy();
    // each price has its own Why?, opening under its row
    fireEvent.click(screen.getByRole('button', { name: 'Why Floor?' }));
    expect(screen.getByText(/Floor is the total cost of ₦23,289,000 plus 10%/)).toBeTruthy();
  });
  it('Bid outcome: Won or Lost; Record outcome waits for the date and the award letter, Lost asks for the reason', async () => {
    await open(4726);
    expect(screen.queryByText(/Prepare the bid’s price and scope/)).toBeNull();   // no recorded submission: the station still records
    const receipt = within(screen.getByLabelText('Receipt'));
    expect(receipt.getByText('₦27,946,800')).toBeTruthy();
    expect(receipt.getByText('Price · Standard')).toBeTruthy();
    expect(receipt.getByText(/PMO Lead Kosisochukwu Alimba, Finance Temisan Agbeyegbe, CEO Dele Momodu/)).toBeTruthy();
    const record = receipt.getByRole('button', { name: 'Record outcome' });
    expect(record.hasAttribute('disabled')).toBe(true);
    expect(receipt.getByText('Choose Won or Lost.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /Won/ }));
    expect(receipt.getByText('The date and the award letter are needed to record Won.')).toBeTruthy();
    expect(record.getAttribute('aria-describedby')).toBeTruthy();
    expect(screen.getByText('The client’s award letter')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /Lost/ }));
    expect(screen.getByRole('textbox', { name: 'Reason' })).toBeTruthy();
    expect(receipt.getByText('The reason is needed to record Lost: the project closes with it.')).toBeTruthy();
    // Lost needs only the reason: no date and no file are asked for
    expect(screen.queryByText('The client’s message (PDF)')).toBeNull();
    expect(screen.queryByText('Date the client decided')).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason' }), { target: { value: 'The client chose a cheaper supplier' } });
    expect(record.hasAttribute('disabled')).toBe(false);
    expect(receipt.queryByText(/needed to record/)).toBeNull();
  });
  it('Bid outcome: the reason the button is off is an amber note above it, not a line under it', async () => {
    await open(4726);
    fireEvent.click(screen.getByRole('radio', { name: /Won/ }));
    const receipt = screen.getByLabelText('Receipt');
    const note = within(receipt).getByText('The date and the award letter are needed to record Won.');
    const button = within(receipt).getByRole('button', { name: 'Record outcome' });
    expect(note.className).toContain('sl-receipt__reason--held');
    expect(note.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
  it('Approvals: the approver decides from the receipt, with what is being approved beside it', async () => {
    await open(4721);
    expect(await screen.findByLabelText('What is being approved')).toBeTruthy();
    const receipt = within(screen.getByLabelText('Receipt'));
    expect(receipt.getByRole('button', { name: 'Approve: PMO Lead approval' }).hasAttribute('disabled')).toBe(false);
    expect(receipt.queryByText('Write a note first.')).toBeNull();
  });
  it('SOW has Download PDF', async () => {
    await open(4727);
    const link = screen.getByRole('link', { name: 'Download PDF' });
    expect(link.getAttribute('href')).toBe('/api/v1/work/4727/sow/pdf');
  });
  it('SOW review has Download PDF, Approve for the client and Return with notes, and no refusal', async () => {
    await open(4728);
    expect(screen.getByRole('link', { name: 'Download PDF' }).getAttribute('href')).toBe('/api/v1/work/4728/sow/pdf');
    expect(screen.getByRole('button', { name: 'Approve for the client: SOW review' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Return with notes: SOW review' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Refuse/ })).toBeNull();
    expect(screen.getByText('Notes, needed only if you return it')).toBeTruthy();
  });
  it('SOW review draws the twelve sections of the SOW, openable and read only, and the prepared-by line', async () => {
    await open(4728);
    const list = await screen.findByRole('list', { name: 'Sections in PSL’s SOW layout' });
    const heads = within(list).getAllByRole('button');
    expect(heads).toHaveLength(12);
    expect(screen.getByText('12 SECTIONS · 2 OPEN')).toBeTruthy();
    expect(within(list).queryByRole('textbox')).toBeNull();
    fireEvent.click(heads[3]);
    expect(heads[3].getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByText('12 SECTIONS · 3 OPEN')).toBeTruthy();
    fireEvent.click(heads[3]);
    expect(heads[3].getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText(/Camala Chelsea, The Product Studio, 10B Admiralty Way, Lagos/)).toBeTruthy();
  });
  it('Client signs offers Signed, Asked for changes and Declined and holds Record signature until the signer’s details and the file are given', async () => {
    await open(4729);
    expect(await screen.findByRole('radio', { name: /Signed/ })).toBeTruthy();
    expect(screen.getByRole('radio', { name: /Asked for changes/ })).toBeTruthy();
    expect(screen.getByRole('radio', { name: /Declined/ })).toBeTruthy();
    expect(screen.getByLabelText('Signer’s name')).toBeTruthy();
    expect(screen.getByLabelText('Signer’s title')).toBeTruthy();
    expect(screen.getByText('Date signed')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Download PDF' })).toBeTruthy();
    const record = screen.getByRole('button', { name: 'Record signature' });
    expect((record as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Choose what the client did.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: /Declined/ }));
    expect(screen.getByRole('button', { name: 'Record the decline' })).toBeTruthy();
    expect(screen.getByLabelText('Why the client declined')).toBeTruthy();
    // 8 Dec 2026 (STATION-f-clientsigns): the hint under the choices says where Asked for changes leads
    expect(document.querySelector('.sl-foot')?.textContent).toContain('the SOW goes back to Tola with the client’s notes.');
  });
  // 8 Dec 2026: sending is optional factory configuration; where it is not set up the PM records the send first (Client signs, step 1)
  it('Client signs without sending set up opens step 1 with the bid’s how and where filled in, and keeps step 2 shut with the reason', async () => {
    resetCommercialLive();
    await open(4735);
    expect(await screen.findByText('Step 1 · Send the SOW to the client')).toBeTruthy();
    expect((screen.getByLabelText('Sent to') as HTMLInputElement).value).toBe('');
    expect(screen.getByRole('combobox', { name: 'How' }).textContent).toContain('Email');   // from the RFP's submission method
    expect((screen.getByLabelText(/^Where/) as HTMLInputElement).value).toBe('procurement@harbourline.example');
    expect(screen.getByRole('button', { name: 'Record that it was sent' })).toHaveProperty('disabled', true);
    expect(screen.getAllByText('Who it was sent to is needed.').length).toBeGreaterThan(0);
    // step 2 stays shut, and the amber note says why instead of the dead end
    expect(screen.getByRole('radio', { name: /Signed/ })).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: 'Record signature' })).toHaveProperty('disabled', true);
    expect(screen.getByText('Record that the SOW was sent first.')).toBeTruthy();
    expect(screen.queryByText('The SOW has not been sent to the client yet.')).toBeNull();
    // recording the send: the line reads back what was recorded and step 2 opens
    fireEvent.change(screen.getByLabelText('Sent to'), { target: { value: 'Tunde Bakare' } });
    const record = screen.getByRole('button', { name: 'Record that it was sent' });
    await waitFor(() => expect(record).toHaveProperty('disabled', false));
    fireEvent.click(record);
    expect((await screen.findAllByText(/Sent to Tunde Bakare by email on/)).length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Record that it was sent' })).toBeNull());
    await waitFor(() => expect(screen.getByRole('radio', { name: /Signed/ })).toHaveProperty('disabled', false));
    expect(screen.queryByText('Record that the SOW was sent first.')).toBeNull();
  });
  it('Client signs shows a recorded send as one read-only line with its proof, and the factory’s own send the same way', async () => {
    await open(4736);
    expect((await screen.findAllByText(/Sent to Tunde Bakare by email on/)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/recorded by Ada Obi/).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: 'sent-email.png' }).getAttribute('href')).toBe('/api/v1/projects/00000000-0000-4000-8000-000000004736/commercial-response/sent/6/proof');
    expect(screen.queryByRole('button', { name: 'Record that it was sent' })).toBeNull();
    expect(screen.getByRole('radio', { name: /Signed/ })).toHaveProperty('disabled', false);
    cleanup();
    await open(4729);
    expect((await screen.findAllByText(/Sent by the factory to Dayo Adesina on/)).length).toBeGreaterThan(0);
  });
  it('after the client asked for changes the SOW station shows their notes, who recorded them and when, the file, and Ask Tola to redraft', async () => {
    await open(4734);
    const note = await screen.findByRole('note');
    expect(within(note).getByText('The client asked for changes')).toBeTruthy();
    expect(note.textContent).toContain('recorded by Ada Obi');
    expect(within(note).getByText(/shorten the overview to two paragraphs/)).toBeTruthy();
    const file = within(note).getByRole('link', { name: 'client-email.pdf' });
    expect(file.getAttribute('href')).toBe('/api/v1/projects/00000000-0000-4000-8000-000000004734/commercial-response/41/files/5');
    fireEvent.click(within(note).getByRole('button', { name: 'Ask Tola to redraft the overview' }));
    // Tola's redraft fills the overview form for the PM to check; nothing is saved until the PM saves it
    expect(await screen.findByText('Tola drafted it. Check every part before you save.')).toBeTruthy();
  });
});

describe('the date the client answered', () => {
  it('is the end of that day, and never after now', () => {
    const now = new Date('2026-12-07T10:00:00');
    expect(respondedAt('2026-12-05', now)).toBe(new Date('2026-12-05T23:59:59').toISOString());
    expect(respondedAt('2026-12-07', now)).toBe(now.toISOString());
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
    for (const id of [4720, 4721, 4722, 4723, 4724, 4725, 4726, 4727, 4728, 4729, 4730, 4731, 4735, 4736]) {
      const [status, body] = reply(`/api/v1/work/${id}${part}`);
      expect(status).toBe(200);
      const validate = ajv.getSchema(schemaOf(path))!;
      expect(validate(body), JSON.stringify(validate.errors)).toBe(true);
    }
  });
});

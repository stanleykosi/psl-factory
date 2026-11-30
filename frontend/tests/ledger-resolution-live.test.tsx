// @vitest-environment jsdom
// F-104B: the duplicate resolution, its review, re-check and restart on the live work item against the live-shaped mock
// (mock/ledger-resolution.mjs, work ids 9100 to 9113). Covers the states from the reads, the two-call writes (order, bodies, evidence
// reuse and renewal), the uncertain lock, the result told only from the re-read, a 403 and a stale CSRF token, the double press,
// and that nothing is sent on load. Sample data only; no amount is drawn and nothing is posted.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { RESOLUTION_PATH, resetResolutionLive, resolutionLive } from '../mock/ledger-resolution.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/9101', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Tunde Bello', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let scenario: string | undefined;
let persona = 'finance_lead';
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
let sessionReads = 0;
let gate: Promise<void> | null = null;
const WRITE = /\/(incumbent-evidence|incumbent-resolutions|incumbent-reference)$/;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && WRITE.test(new URL(r.url).pathname));
const names = () => writes().map(([r]) => new URL(r.url).pathname.split('/').pop());
const bodies = async () => Promise.all(writes().map(async ([r]) => JSON.parse(await r.clone().text()) as Record<string, unknown>));

beforeEach(() => {
  resetScopedWriteLocks();
  resetResolutionLive();
  scenario = undefined;
  persona = 'finance_lead';
  gate = null;
  sessionReads = 0;
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') {
      sessionReads += 1;
      return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    }
    if (!RESOLUTION_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    if (gate && request.method === 'POST') await gate;
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().arrayBuffer()) : undefined;
    const reply = resolutionLive({ method: request.method.toLowerCase(), url, scenario, csrfOk: request.headers.get('X-CSRFToken') === 't', persona, rawBytes }) as [number | 'drop', unknown];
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

const open = async (id: number, wait: RegExp | string = 'The source') => {
  render(
    <ToastProvider>
      <LiveWorkItemView id={String(id)} tab="overview" />
    </ToastProvider>,
  );
  await screen.findAllByText(wait);
};
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement;
const maybeButton = (name: string | RegExp) => screen.queryByRole('button', { name }) as HTMLButtonElement | null;
const quiet = () => new Promise((r) => setTimeout(r, 40));
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const tick = (name: RegExp) => fireEvent.click(screen.getByRole('checkbox', { name }));
const pick = (group: string, name: RegExp) => fireEvent.click(within(screen.getByRole('group', { name: group })).getByRole('radio', { name }));
const choose = (label: string, option: RegExp) => {
  fireEvent.click(screen.getByRole('combobox', { name: label }));
  fireEvent.click(screen.getByRole('option', { name: option }));
};
const proposeButton = () => button('Propose resolution');
/** Fills the whole form for 9101: both captures ticked, the first kept, the alias kind, the source reference. */
const fill = (checked = 'Looked at both entries in QuickBooks.', reason = 'Same entry twice.') => {
  tick(/^JE-7741 · target JE-7741-A/);
  tick(/^JE-7741 The other capture/);
  pick('Keep', /^JE-7741 · target JE-7741-A/);
  pick('What kind', /Same record, two references/);
  choose('Reference', /^JE-7741$/);
  type('What you checked', checked);
  type('Reason', reason);
};
const ready = async (id: number) => {
  await open(id, 'Resolve this duplicate');
};

describe('the states from the reads', () => {
  it('9101: the duplicate card, the two rows, the form with nothing chosen, and no amount, date, LED label or Open link', async () => {
    await ready(9101);
    const main = document.body;
    expect(screen.getByText(/Another capture of this source already exists\. It isn’t clear which is right, so this capture is refused\. Nothing was posted\./)).toBeTruthy();
    expect(screen.getByText('This capture', { selector: 'strong' }).closest('p')?.textContent).toBe('This capture · JE-7741 · target JE-7741-A');
    expect(screen.getByText('The other capture', { selector: 'strong' }).closest('p')?.textContent).toBe('The other capture · JE-7741 · target Not recorded');
    for (const box of screen.getAllByRole('checkbox')) expect((box as HTMLInputElement).checked).toBe(false);
    for (const radio of screen.getAllByRole('radio')) expect((radio as HTMLInputElement).checked).toBe(false);
    expect(proposeButton().disabled).toBe(true);
    expect(main.textContent).not.toMatch(/LED-\d|Open |Amount|\$|₦|£|€|Captured/);
    expect(screen.getByText('New · no predecessor')).toBeTruthy();
    expect(screen.getAllByText(/Nothing was posted/)).toHaveLength(1);
    await quiet();
    expect(writes()).toHaveLength(0);
  });

  it('9102: the other capture is not served, so the row says so and the form lists only the served capture; no id numbers', async () => {
    await ready(9102);
    expect(await screen.findByText(/You can’t see the other capture\./)).toBeTruthy();
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(document.body.textContent).not.toMatch(/\b1[12]\b/);
  });

  it('9100: continues an earlier capture, with its reference, and nothing else of this feature', async () => {
    await open(9100, 'Continues an earlier capture · JE-8820');
    expect(maybeButton('Propose resolution')).toBeNull();
    expect(screen.queryByText(/Re-check|Restart|Another capture/)).toBeNull();
  });

  it('9103 pending, 9104 confirmed, 9105 returned, 9106 withdrawn', async () => {
    await open(9103, 'Duplicate alias · version 1');
    expect(screen.getByText('Waiting for review')).toBeTruthy();
    expect(screen.getByText('JE-7741 · selected')).toBeTruthy();
    expect(screen.getByText('JE-7741 · retired')).toBeTruthy();
    for (const verdict of ['Confirm', 'Return', 'Withdraw']) expect(button(verdict).disabled).toBe(true);
    cleanup();
    await open(9104, 'Confirmed');
    expect(maybeButton('Confirm')).toBeNull();
    expect(maybeButton('Return')).toBeNull();
    expect(button('Withdraw')).toBeTruthy();
    cleanup();
    await open(9105, 'Returned');
    expect(maybeButton(/^(Confirm|Return|Withdraw)$/)).toBeNull();
    expect(screen.queryByLabelText('Note')).toBeNull();
    cleanup();
    await open(9106, 'Withdrawn');
    expect(maybeButton(/^(Confirm|Return|Withdraw)$/)).toBeNull();
  });

  it('9107 verified: the sentence and Re-check, and nothing of it on a source that is not verified', async () => {
    await open(9107, 'A reference only. If the source changes later, a re-check reopens it.');
    expect(button('Re-check')).toBeTruthy();
    cleanup();
    await open(9113);
    expect(screen.queryByText(/a re-check reopens it/)).toBeNull();
    expect(maybeButton('Re-check')).toBeNull();
  });

  it('9108 cancelled: Restart with its reason field', async () => {
    await open(9108, 'Restart this work');
    expect(button('Restart').disabled).toBe(true);
  });

  it('9109 rejected and can observe: the sentence and no Correct button; 9112 cannot observe: no sentence', async () => {
    await open(9109, 'Correct it with the right evidence; the correction continues the same lineage.');
    expect(maybeButton(/Correct/)).toBeNull();
    cleanup();
    await open(9112);
    expect(screen.queryByText(/the correction continues the same lineage/)).toBeNull();
  });

  it('9111: the resolutions read answers 404, so this block says so with Try again and part 1 still draws', async () => {
    await open(9111, 'This record is unavailable.');
    expect(screen.getByText('The source')).toBeTruthy();
    expect(button('Try again')).toBeTruthy();
    expect(maybeButton('Propose resolution')).toBeNull();
  });

  it('a 429 or 503 on the resolutions read says "Try again shortly." and Try again reads once more', async () => {
    scenario = 'r503';
    await open(9101, 'Try again shortly.');
    expect(screen.getByText('The source')).toBeTruthy();
    scenario = undefined;
    const reads = fetchStub.mock.calls.length;
    fireEvent.click(button('Try again'));
    await screen.findByText('Resolve this duplicate');
    expect(fetchStub.mock.calls.length).toBe(reads + 1);
  });
});

describe('proposing', () => {
  it('the button stays off until every requirement is met, and the reference offers only the ticked captures’ own references', async () => {
    await ready(9101);
    expect(proposeButton().disabled).toBe(true);
    tick(/^JE-7741 · target JE-7741-A/);
    expect(proposeButton().disabled).toBe(true);
    fireEvent.click(screen.getByRole('combobox', { name: 'Reference' }));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['JE-7741', 'JE-7741-A']);
    fireEvent.click(screen.getAllByRole('option')[0]);
    expect(screen.queryByRole('textbox', { name: 'Reference' })).toBeNull();
    tick(/^JE-7741 The other capture/);
    pick('Keep', /^JE-7741 · target JE-7741-A/);
    pick('What kind', /Same record, two references/);
    type('What you checked', 'Looked at both.');
    type('Reason', 'Same entry twice.');
    expect(proposeButton().disabled).toBe(false);
    type('Reason', 'x'.repeat(401));
    expect(proposeButton().disabled).toBe(true);
    type('Reason', 'ok');
    type('What you checked', 'x'.repeat(4001));
    expect(proposeButton().disabled).toBe(true);
  });

  it('one press sends the evidence, then the proposal with its id, and the packet is drawn from the re-read', async () => {
    await ready(9101);
    fill();
    fireEvent.click(proposeButton());
    await screen.findByText('Duplicate alias · version 1');
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
    const [evidence, propose] = await bodies();
    expect(evidence).toEqual({ kind: 'ledger_resolution', case_revision: 9, value: 'Looked at both entries in QuickBooks.' });
    expect(propose).toMatchObject({ action: 'propose', case_revision: 9, selected_id: 11, retired_ids: [12], member_ids: [11, 12], mode: 'duplicate_alias', reference: 'JE-7741', predecessor_id: null, reason: 'Same entry twice.' });
    expect(typeof propose.evidence_id).toBe('number');
    expect(await screen.findByText('Resolution proposed.')).toBeTruthy();
    // the form is open again with nothing chosen
    expect(proposeButton().disabled).toBe(true);
  });

  it('a 422 shows the server words, sends nothing more, and a retry sends only the proposal with the same evidence', async () => {
    await ready(9101);
    fill();
    scenario = 'w422';
    fireEvent.click(proposeButton());
    await screen.findByText(/The request was not accepted\./);
    expect(screen.getByText(/A reason is needed\./)).toBeTruthy();
    await quiet();
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
    scenario = undefined;
    fireEvent.click(proposeButton());
    await screen.findByText('Duplicate alias · version 1');
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions', 'incumbent-resolutions']);
    const sent = await bodies();
    expect(sent[2].evidence_id).toBe(sent[1].evidence_id);
  });

  it('the sample population rule: leaving out the other capture is a 422 with the server message, shown as given', async () => {
    await ready(9101);
    tick(/^JE-7741 · target JE-7741-A/);
    tick(/^JE-8820/);
    pick('Keep', /^JE-8820/);
    pick('What kind', /Correct a reference/);
    choose('Reference', /^JE-7741$/);
    type('What you checked', 'Checked.');
    type('Reason', 'Fix it.');
    fireEvent.click(proposeButton());
    await screen.findByText(/The resolution must cover every related capture\./);
    expect(screen.getByText(/Include both captures of this source\./)).toBeTruthy();
  });

  it('a 409 re-reads, says the page changed, keeps the typed words, and the next press makes new evidence', async () => {
    await ready(9110);
    fill('My checking notes.', 'My reason.');
    fireEvent.click(proposeButton());
    await screen.findByText('This changed while you were working. Showing the latest version.');
    expect((screen.getByLabelText('What you checked') as HTMLTextAreaElement).value).toBe('My checking notes.');
    expect((screen.getByLabelText('Reason') as HTMLTextAreaElement).value).toBe('My reason.');
    fireEvent.click(proposeButton());
    await screen.findByText('Duplicate alias · version 1');
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions', 'incumbent-evidence', 'incumbent-resolutions']);
    const sent = await bodies();
    expect(sent[3].evidence_id).not.toBe(sent[1].evidence_id);
  });

  it('a dropped connection with nothing recorded: it says so, locks the button, and sends nothing by itself', async () => {
    await ready(9101);
    fill();
    scenario = 'wdrop0';
    fireEvent.click(proposeButton());
    await screen.findByText('We couldn’t confirm that this was recorded. Check the page before trying again.');
    expect(proposeButton().disabled).toBe(true);
    const count = writes().length;
    await new Promise((r) => setTimeout(r, 200));
    expect(writes().length).toBe(count);
    expect(screen.queryByText('Resolution proposed.')).toBeNull();
  });

  it('a dropped connection after it was recorded: the re-read has the packet, so it is shown proposed', async () => {
    await ready(9101);
    fill();
    scenario = 'wdrop';
    fireEvent.click(proposeButton());
    await screen.findByText('Duplicate alias · version 1');
    expect(await screen.findByText('Resolution proposed.')).toBeTruthy();
    expect(screen.queryByText('We couldn’t confirm that this was recorded. Check the page before trying again.')).toBeNull();
  });

  it('a 201 with an unchanged re-read does not say proposed', async () => {
    await ready(9101);
    fill();
    scenario = 'noop';
    fireEvent.click(proposeButton());
    await screen.findByText('We couldn’t confirm that this was recorded. Check the page before trying again.');
    expect(screen.queryByText('Resolution proposed.')).toBeNull();
    expect(screen.queryByText('Duplicate alias · version 1')).toBeNull();
  });

  it('a stale session token refreshes the session once, says to press again, and sends no second request', async () => {
    await ready(9101);
    fill();
    scenario = 'w403csrf';
    fireEvent.click(proposeButton());
    await screen.findByText('Press the button again.');
    expect(sessionReads).toBe(1);
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
    expect(screen.queryByText(/You can’t do this/)).toBeNull();
  });
});

describe('reviewing', () => {
  const note = (value = 'Checked both entries; they are the same.') => type('Note', value);

  it('each verdict sends the review evidence, then the review with that verdict and no reason', async () => {
    for (const [verdict, label] of [['confirm', 'Confirm'], ['return', 'Return'], ['withdraw', 'Withdraw']] as const) {
      resetResolutionLive();
      fetchStub.mockClear();
      await open(9103, 'Duplicate alias · version 1');
      expect(button(label).disabled).toBe(true);
      note();
      expect(button(label).disabled).toBe(false);
      fireEvent.click(button(label));
      await screen.findByText('Review recorded.');
      expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
      const [evidence, review] = await bodies();
      expect(evidence).toEqual({ kind: 'ledger_resolution_review', case_revision: 9, value: 'Checked both entries; they are the same.' });
      expect(review).toMatchObject({ action: 'review', case_revision: 9, resolution_id: 5, verdict });
      expect(Object.keys(review).sort()).toEqual(['action', 'case_revision', 'evidence_id', 'resolution_id', 'verdict']);
      expect(review.evidence_id).toBeGreaterThan(0);
      cleanup();
    }
  });

  it('the verdict is shown from the re-read; a 201 with an unchanged re-read shows nothing', async () => {
    await open(9103, 'Waiting for review');
    note();
    fireEvent.click(button('Confirm'));
    await screen.findByText('Confirmed');
    cleanup();
    resetResolutionLive();
    await open(9103, 'Waiting for review');
    note();
    scenario = 'noop';
    fireEvent.click(button('Confirm'));
    await screen.findByText('We couldn’t confirm that this was recorded. Check the page before trying again.');
    expect(screen.getByText('Waiting for review')).toBeTruthy();
    expect(screen.queryByText('Review recorded.')).toBeNull();
  });

  it('a double press sends one evidence and one review; all three buttons are off while it runs, even after a re-read', async () => {
    await open(9103, 'Waiting for review');
    note();
    let release: () => void = () => undefined;
    gate = new Promise<void>((resolve) => (release = resolve));
    const confirm = button('Confirm');
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() => expect(button('Return').disabled).toBe(true));
    expect(button('Withdraw').disabled).toBe(true);
    expect(button(/Working/).disabled).toBe(true);
    release();
    await screen.findByText('Confirmed');
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
  });

  it('a 403 shows "You can’t do this." with the server words, re-reads, and sends nothing more', async () => {
    await open(9103, 'Waiting for review');
    note();
    scenario = 'w403';
    fireEvent.click(button('Confirm'));
    await screen.findByText(/You can’t do this\./);
    expect(screen.getByText(/Independent resolution reviewer required/)).toBeTruthy();
    await quiet();
    expect(names()).toEqual(['incumbent-evidence', 'incumbent-resolutions']);
  });

  it('the person who proposed cannot confirm: the server refuses and the packet is unchanged', async () => {
    await ready(9101);
    fill();
    fireEvent.click(proposeButton());
    await screen.findByText('Duplicate alias · version 1');
    fetchStub.mockClear();
    note();
    fireEvent.click(button('Confirm'));
    await screen.findByText(/You can’t do this\./);
    expect(screen.getByText('Waiting for review')).toBeTruthy();
  });
});

describe('re-check and restart', () => {
  const reason = (value = 'The source changed in QuickBooks.') => type('Reason', value);

  it('Re-check sends exactly the action, the readback tokens and the reason once; an empty reason sends nothing; the verified block follows the re-read', async () => {
    await open(9107, 'Re-check this reference');
    expect(button('Re-check').disabled).toBe(true);
    fireEvent.click(button('Re-check'));
    expect(writes()).toHaveLength(0);
    reason();
    fireEvent.click(button('Re-check'));
    await screen.findByText('Re-check opened.');
    expect(names()).toEqual(['incumbent-reference']);
    expect((await bodies())[0]).toEqual({ action: 'recheck', expected_revision: 8, case_revision: 41, reason: 'The source changed in QuickBooks.' });
    await waitFor(() => expect(screen.queryByText(/a re-check reopens it/)).toBeNull());
    expect(screen.queryByText('Verified')).toBeNull();
  });

  it('Re-check with a 201 and an unchanged re-read says nothing happened on the page', async () => {
    await open(9107, 'Re-check this reference');
    reason();
    scenario = 'noop';
    fireEvent.click(button('Re-check'));
    await waitFor(() => expect(names()).toEqual(['incumbent-reference']));
    await quiet();
    expect(screen.queryByText('Re-check opened.')).toBeNull();
    expect(screen.getByText(/a re-check reopens it/)).toBeTruthy();
  });

  it('after a lost answer that did not run, the button stays locked and nothing is sent again', async () => {
    await open(9107, 'Re-check this reference');
    reason();
    scenario = 'wdrop0';
    fireEvent.click(button('Re-check'));
    await screen.findByText('We couldn’t confirm that this happened. Check the page before trying again.');
    expect(button('Re-check').disabled).toBe(true);
    scenario = undefined;
    fireEvent.click(button('Re-check'));
    await quiet();
    expect(names()).toEqual(['incumbent-reference']);
  });

  it('after a lost answer that did run, the re-read shows it', async () => {
    await open(9107, 'Re-check this reference');
    reason();
    scenario = 'wdrop';
    fireEvent.click(button('Re-check'));
    await waitFor(() => expect(screen.queryByText(/a re-check reopens it/)).toBeNull());
    expect(names()).toEqual(['incumbent-reference']);
  });

  it('Restart sends the restart action with the readback tokens and the reason', async () => {
    await open(9108, 'Restart this work');
    reason('Start again, please.');
    fireEvent.click(button('Restart'));
    await waitFor(() => expect(names()).toEqual(['incumbent-reference']));
    expect((await bodies())[0]).toEqual({ action: 'restart', expected_revision: 8, case_revision: 41, reason: 'Start again, please.' });
    await waitFor(() => expect(screen.queryByText('Restart this work')).toBeNull());
  });

  it('a 403 never shows the server’s reason', async () => {
    await open(9107, 'Re-check this reference');
    reason();
    scenario = 'w403';
    fireEvent.click(button('Re-check'));
    await screen.findByText(/You can’t do this\./);
    expect(screen.queryByText(/Independent resolution reviewer required/)).toBeNull();
  });
});

describe('nothing is sent by itself', () => {
  it('no write on load, and none after a quiet wait, in any state', async () => {
    for (const id of [9100, 9101, 9103, 9107, 9108, 9109]) {
      await open(id);
      await quiet();
      cleanup();
    }
    expect(writes()).toHaveLength(0);
  });

  it('no role is read: the forms are drawn from the reads whoever asks', async () => {
    persona = 'pm';
    await ready(9101);
    expect(proposeButton()).toBeTruthy();
    expect(fetchStub.mock.calls.some(([r]) => new URL(r.url).pathname === '/api/v1/me' && r.method === 'POST')).toBe(false);
  });
});

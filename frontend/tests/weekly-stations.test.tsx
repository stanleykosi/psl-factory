// @vitest-environment jsdom
// L10 Weekly client report on the station boards (10 Dec 2026): The week, The update, PMO Lead review, Send to the client. The fetch stand-in is
// the weekly stations mock itself (mock/weekly-stations-live.mjs), so the reads (work, tracking, the report) and the writes (decide, correct, record
// the send) are its own shapes. 6301 is the PMO Lead's review (the reader's turn), 6302 is stuck because the sources changed, 6303 is the PM's
// update under review, 6304 is approved and waiting for the PM to record the send, 6305 is sent.
import { readFileSync } from 'node:fs';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { WEEKLY_STATIONS_PATH, resetWeeklyStationsLive, weeklyStationsLive } from '../mock/weekly-stations-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/6301', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Kosisochukwu Eze', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/(reviews|weekly-report|weekly-report\/sent)$/.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetWeeklyStationsLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!WEEKLY_STATIONS_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = weeklyStationsLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'ceo', rawBytes }) as [number, unknown];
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
const bar = () => screen.getByRole('list', { name: /Weekly report stations in order/ });
const station = (n: number, name: RegExp) => fireEvent.click(within(bar()).getByRole('button', { name: new RegExp(`^0${n}.*${name.source}`) }));

describe('four stations: The week, The update, PMO Lead review, Send to the client', () => {
  it('the bar names the four, the PMO Lead’s turn is the review, and each station draws its own page', async () => {
    await open(6301, 'What the client will see');
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(4);
    for (const name of ['The week', 'The update', 'PMO Lead review', 'Send to the client']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(within(bar()).getAllByText('Done')).toHaveLength(2);
    // the week: Tola's records, read only; what the factory cannot store reads PSL to confirm; nothing can be removed
    station(1, /The week/);
    expect(screen.getByText(/Tola gathered it/)).toBeTruthy();
    const row = screen.getByText(/Driver app login screens: finished/).closest('.st-row') as HTMLElement;
    expect(row.textContent).toContain('Wed 9 Dec');
    expect(screen.queryByRole('button', { name: /^Remove/ })).toBeNull();
    expect(screen.getByText(/Choosing which records Tola uses, or putting one back, is PSL to confirm\./)).toBeTruthy();
    const week = screen.getByLabelText('Receipt');
    expect(within(week).getByText('Records kept').nextSibling?.textContent).toBe('6');
    expect(within(week).getByText('Milestones').nextSibling?.textContent).toBe('2');
    expect(screen.queryByRole('button', { name: /Use these records|Approve|Send for review/ })).toBeNull();
    // the update: read only for the PMO Lead, the colours are PSL to confirm
    station(2, /The update/);
    expect(screen.getByText(/Tola’s weekly update · read only/)).toBeTruthy();
    expect(within(screen.getByLabelText('Receipt')).getByText('Overall colour').nextSibling?.textContent).toBe('PSL to confirm');
    expect((screen.getByRole('textbox', { name: 'Risks' }) as HTMLTextAreaElement).readOnly).toBe(true);
    // send: nothing approved yet, nothing claimed
    station(4, /Send to the client/);
    expect(screen.getByText('Not sent')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Record that it was sent/ })).toBeNull();
    expect(screen.getByText(/the subject and the covering note, and sending by WhatsApp are PSL to confirm\./)).toBeTruthy();
  });

  it('the review shows only what the PM changed from Tola’s update, then the report as the client will see it', async () => {
    await open(6301, 'What the client will see');
    const pair = screen.getByRole('group', { name: 'Risks changed' });
    expect(pair.textContent).toContain('Tola wrote');
    expect(pair.textContent).toContain('We are following up with the client.');
    expect(pair.textContent).toContain('Camala Chelsea changed to');
    expect(pair.textContent).toContain('three emails have had no reply');
    expect(screen.getByText('1 change · Camala Chelsea, 11 Dec 09:40')).toBeTruthy();
    expect(screen.getByText('Check the draft against the project records')).toBeTruthy();
    expect(screen.getByText('Timeline · The release date is agreed in the plan.')).toBeTruthy();
    // the report as it reads, every section, read only
    expect(screen.getByRole('group', { name: 'Summary' }).textContent).toContain('Dispatch dashboard wireframes move to 14 December.');
  });

  it('approving sends one request with a note it can say truthfully, and the page moves to the send only when the re-read shows it', async () => {
    await open(6301, 'What the client will see');
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/6301/reviews', body: { kind: 'document', expected_revision: 7, case_revision: 12, version_id: 9301, verdict: 'approve', source_check: 'checked', note: 'Approved.' } }]);
    await screen.findByText('Send the weekly update');
    expect(within(bar()).getAllByText('Done')).toHaveLength(3);
    station(3, /PMO Lead review/);
    await screen.findByText(/Approved\. The PM sends it to the client\./);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
  });

  it('Return and Refuse wait for a reason and say why; a reason sends the PMO Lead’s own words', async () => {
    await open(6301, 'What the client will see');
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getAllByRole('button').map((b) => b.textContent).filter((t) => /^(Download PDF|Approve|Return|Refuse)$/.test(t ?? ''))).toEqual(['Download PDF', 'Approve', 'Return', 'Refuse']);
    expect((within(receipt).getByRole('button', { name: 'Return' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(receipt).getByText('Write a reason to return or refuse it.')).toBeTruthy();
    fireEvent.change(within(receipt).getByLabelText('Reason, needed only if you return it'), { target: { value: 'Say who owns the dependency.' } });
    fireEvent.click(within(receipt).getByRole('button', { name: 'Return' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ verdict: 'return', note: 'Say who owns the dependency.' });
    await screen.findByText(/Tola is writing the update|Tola’s weekly update/);
  });
});

describe('sources changed since Tola drafted', () => {
  it('says so in plain words with one button on the station, and no technical text', async () => {
    await open(6302, 'Sources changed since Tola drafted.');
    const box = screen.getByRole('group', { name: 'The records changed' });
    expect(within(box).getByRole('button', { name: 'Refresh the report' })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Why it is stuck|inventory changed|source snapshot/);
    expect(within(box).getByText('Changed since Tola drafted: Issue ISS-001, Action ACT-3.')).toBeTruthy();
    expect(within(box).getByText(/it goes back to the PMO Lead for a new review/)).toBeTruthy();
    // the page offers no decision while the sources are not reviewed
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
  });

  it('pressing it sends the existing correction with the words as they are, and the box goes only when the re-read shows it', async () => {
    await open(6302, 'Sources changed since Tola drafted.');
    fireEvent.click(screen.getByRole('button', { name: 'Refresh the report' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [call] = await sent();
    expect(call.path).toBe('/api/v1/work/6302/weekly-report');
    expect(call.body).toMatchObject({ reason: 'Reviewed the sources that changed.', expected_revision: 7, case_revision: 12, selection: { template_id: 3, content_id: null } });
    const parts = call.body.parts as Record<string, { text: string; evidence_ids: number[] }>;
    expect(Object.keys(parts)).toEqual(['status', 'risks', 'timeline', 'next_steps']);
    expect(parts.risks).toEqual({ text: 'Sign-off of the driver app screens is five days late, and three emails have had no reply.', evidence_ids: [11, 12] });
    await waitFor(() => expect(screen.queryByRole('group', { name: 'The records changed' })).toBeNull());
  });

  it('a reader who cannot correct sees the words and no button', async () => {
    await open(6301, 'What the client will see');
    expect(screen.queryByRole('button', { name: 'Refresh the report' })).toBeNull();
  });
});

describe('the Costing row rules on the update', () => {
  const update = async () => {
    await open(6303, 'What the client will see');
    station(2, /The update/);
    await screen.findByText(/Tola’s weekly update · change anything/);
  };
  it('a row is label, field, Why? and nothing after it; there are no source chips and no Keep, Edit or Remove buttons', async () => {
    await update();
    const row = screen.getByRole('textbox', { name: 'Risks' }).closest('.st-row') as HTMLElement;
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(row.querySelector('.sl-source__chip, .sl-source')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)\b/ })).toBeNull();
  });

  it('click into a field to edit it; the Changed tag floats on the field and moves nothing', async () => {
    await update();
    const field = screen.getByRole('textbox', { name: 'Risks' }) as HTMLTextAreaElement;
    const row = field.closest('.st-row') as HTMLElement;
    const before = [...row.children].map((c) => c.tagName + c.className);
    fireEvent.change(field, { target: { value: 'The client has gone quiet.' } });
    const tag = within(row).getByText(/^Changed · was “Sign-off of the driver app screens is five days…”$/);
    expect(tag.className).toBe('st-was');
    expect([...row.children].map((c) => c.tagName + c.className)).toEqual(before);
    expect(within(screen.getByLabelText('Receipt')).getByText('Changed by you').nextSibling?.textContent).toBe('1');
    fireEvent.change(field, { target: { value: 'Sign-off of the driver app screens is five days late, and three emails have had no reply.' } });
    expect(within(row).queryByText(/^Changed · was/)).toBeNull();
  });

  it('sending it for review needs a change and a reason, then sends the parts as typed and each part’s own citations', async () => {
    await update();
    const receipt = screen.getByLabelText('Receipt');
    const button = within(receipt).getByRole('button', { name: 'Send for review' }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(within(receipt).getByText('Change a section first.')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Risks' }), { target: { value: 'The client has gone quiet.' } });
    expect(within(receipt).getByText('Say why you are changing it.')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason for the change' }), { target: { value: 'A third email had no reply.' } });
    fireEvent.click(within(receipt).getByRole('button', { name: 'Send for review' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [call] = await sent();
    expect(call.path).toBe('/api/v1/work/6303/weekly-report');
    expect(call.body).toMatchObject({ reason: 'A third email had no reply.', draft_id: null, selection: { content_id: null } });
    expect((call.body.parts as Record<string, { text: string; evidence_ids: number[] }>).risks).toEqual({ text: 'The client has gone quiet.', evidence_ids: [11, 12] });
  });

  it('the summary is sticky and only as tall as its content; tags and choices are only as wide as their words', () => {
    const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    const rule = /\.sl-receipt \{[^}]*\}/.exec(css)?.[0] ?? '';
    expect(rule).toMatch(/position: sticky/);
    expect(rule).toMatch(/align-self: start/);
    const rows = readFileSync('src/features/stations/stations.css', 'utf8');
    expect(/\.st-was \{[^}]*\}/.exec(rows)?.[0]).toMatch(/position: absolute/);
    expect(/\.st-choices \{[^}]*\}/.exec(rows)?.[0]).toMatch(/inline-flex/);
    expect(css).toMatch(/\.sl-sticky/);
  });
});

describe('Download PDF on the PMO Lead review', () => {
  it('is at the top of the right panel, before the review chain, and prints the report as the client will see it', async () => {
    const print = vi.fn();
    vi.stubGlobal('print', print);
    await open(6301, 'What the client will see');
    const receipt = screen.getByLabelText('Receipt');
    const download = within(receipt).getByRole('button', { name: 'Download PDF' });
    const body = receipt.querySelector('.sl-receipt__body') as HTMLElement;
    expect(body.firstElementChild?.textContent).toBe('What the client will see');
    expect(download.compareDocumentPosition(within(receipt).getByLabelText('Review')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const page = screen.getByLabelText('Weekly client report, as the client will see it');
    expect(within(page).getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(['Summary', 'Status', 'Risks', 'Timeline', 'Next steps']);
    expect(page.textContent).toContain('Weekly update · Harbourline Fleet Tracker');
    expect(page.textContent).toContain('three emails have had no reply');
    fireEvent.click(download);
    expect(print).toHaveBeenCalledTimes(1);
    const css = readFileSync('src/features/workspace/weekly-stations.css', 'utf8');
    expect(css).toMatch(/\.wk-doc \{ display: none; \}/);
    expect(css).toMatch(/@media print[^]*body:not\(\.shell-check-session\):has\(\.wk-doc\) \* \{ visibility: hidden/);
  });
  it('is on the review station only, and not before there is a report to download', async () => {
    await open(6301, 'What the client will see');
    station(2, /The update/);
    await screen.findByText(/Tola’s weekly update/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
  });
  it('the review chain says who sent it for review, who must approve and who sends it', async () => {
    await open(6301, 'What the client will see');
    const lines = within(within(screen.getByLabelText('Receipt')).getByLabelText('Review')).getAllByRole('listitem').map((li) => li.textContent);
    expect(lines[0]).toMatch(/^✓PMSent for review · version 2$/);
    expect(lines[1]).toBe('2PMO LeadYour approval is needed');
    expect(lines[2]).toBe('3PMSends it to the client after approval');
  });
});

describe('the send', () => {
  it('records the send with who, how and when, and the page says sent only after the re-read', async () => {
    await open(6304, 'Send the weekly update');
    const receipt = screen.getByLabelText('Receipt');
    const record = within(receipt).getByRole('button', { name: 'Record that it was sent' }) as HTMLButtonElement;
    expect(record.disabled).toBe(true);
    expect(within(receipt).getByText('Say who it was sent to.')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Who it was sent to' }), { target: { value: 'Adaora Nwosu' } });
    fireEvent.click(screen.getByRole('radio', { name: 'WhatsApp' }));
    fireEvent.click(within(receipt).getByRole('button', { name: 'Record that it was sent' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [call] = await sent();
    expect(call.path).toBe('/api/v1/work/6304/weekly-report/sent');
    expect(call.body).toMatchObject({ sent_to: 'Adaora Nwosu', how: 'whatsapp', expected_revision: 8, case_revision: 13 });
    await screen.findByText('Sent to the client');
    expect(screen.getAllByText(/Sent to Adaora Nwosu by whatsapp/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Record that it was sent' })).toBeNull();
  });

  it('a sent report is every station done and readable, and past stations change nothing', async () => {
    await open(6305, 'Sent to the client');
    expect(within(bar()).getAllByText('Done')).toHaveLength(4);
    station(2, /The update/);
    await screen.findByText(/Tola’s weekly update · read only/);
    expect((screen.getByRole('textbox', { name: 'Risks' }) as HTMLTextAreaElement).readOnly).toBe(true);
    expect(screen.queryByRole('button', { name: 'Send for review' })).toBeNull();
    station(3, /PMO Lead review/);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });
});

describe('on a phone', () => {
  it('the bar is the compact one, the work comes before the receipt card, and the decision is in the sticky bar', async () => {
    phoneWidth();
    await open(6301, 'What the client will see');
    const phoneBar = screen.getByRole('region', { name: 'Stations' });
    expect(within(phoneBar).getByText(/3 of 4/)).toBeTruthy();
    expect(within(phoneBar).getAllByRole('button', { name: /^Station 0\d/ })).toHaveLength(4);
    const work = screen.getByRole('region', { name: 'PMO Lead review' });
    const card = screen.getByLabelText('Receipt');
    expect(work.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(card).getByRole('button', { name: 'Download PDF' })).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getAllByRole('button').map((b) => b.textContent)).toEqual(['Approve', 'Return', 'Refuse']);
    fireEvent.click(within(phoneBar).getByRole('button', { name: /^Station 02, The update/ }));
    await screen.findByText(/Tola’s update/);
  });
  it('the sources-changed button is full width and tap-sized, and the update boxes take 16px text', () => {
    const css = readFileSync('src/features/workspace/weekly-stations.css', 'utf8');
    expect(css).toMatch(/\.wk-area \{ min-height: 88px; font-size: 16px; \}/);
    expect(css).toMatch(/\.wk-sources \.psl-btn \{ width: 100%; min-height: 44px;/);
    expect(css).toMatch(/\.wk-download \{ width: 100%; min-height: 44px;/);
  });
});

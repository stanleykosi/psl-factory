// @vitest-environment jsdom
// L11 Leadership report on the station boards (10 Dec 2026): The period, Draft, Review, Publish. The fetch stand-in is the leadership mock itself
// (mock/leadership-live.mjs), so the reads (work, tracking, the report) and the writes (decide, correct) are its own shapes. 7109 is a monthly report
// whose review is the reader's turn, 7110 is delivered, 7111 is still being drafted, 7112 is the Tuesday update (no review).
import { readFileSync } from 'node:fs';

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ToastProvider } from '@/components';
import { periodWords, stationOf, wordCount, type Report } from '@/features/leadership-report/model';
import { LiveWorkItemView } from '@/features/work-item/live/LiveWorkItemView';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

// @ts-expect-error plain ESM module without type declarations
import { LEADERSHIP_PATH, leadershipLive, resetLeadershipLive } from '../mock/leadership-live.mjs';

vi.mock('@/shell/AppShell', () => ({ usePhoneBack: () => undefined }));
vi.mock('next/navigation', () => ({ usePathname: () => '/work/7109', useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const me = { name: 'Ojowa Odunayo', destinations: [], startable_lines: [], csrf_token: 't', assistant_agents: [] };
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const writes = () => fetchStub.mock.calls.filter(([r]) => r.method === 'POST' && /\/(reviews|leadership-report)$/.test(new URL(r.url).pathname));
const sent = async () => Promise.all(writes().map(async ([r]) => ({ path: new URL(r.url).pathname, body: JSON.parse(await r.clone().text()) as Record<string, unknown> })));
const phoneWidth = () => vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {} }));

beforeEach(() => {
  resetScopedWriteLocks();
  resetLeadershipLive();
  setCsrfToken('t');
  fetchStub = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/me') return json(200, me);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 't', signed_in: true, next_url: '/' });
    if (!LEADERSHIP_PATH.test(url.pathname)) return json(404, { code: 'not_found', message: 'This record is unavailable.' });
    const rawBytes = request.method === 'POST' ? Buffer.from(await request.clone().text()) : undefined;
    const [status, body] = leadershipLive({ method: request.method.toLowerCase(), url, scenario: undefined, csrfOk: request.headers.get('X-CSRFToken') === 't', persona: 'ceo', rawBytes }) as [number, unknown];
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
const bar = () => screen.getByRole('list', { name: /Leadership report stations in order/ });
const station = (n: number, name: RegExp) => fireEvent.click(within(bar()).getByRole('button', { name: new RegExp(`^0${n}.*${name.source}`) }));
const readback = (id: number) => (leadershipLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/leadership-report`), scenario: undefined, csrfOk: true, persona: 'ceo' }) as [number, Report])[1];

describe('the words the stations use', () => {
  it('a period ends at the start of the next day, so the last day shown is the one before', () => {
    expect(periodWords({ start_at: '2026-10-31T23:00:00+00:00', end_at: '2026-11-30T23:00:00+00:00' })).toBe('1 Nov to 30 Nov 2026');
    expect(periodWords({ start_at: '2026-12-30T23:00:00+00:00', end_at: '2027-01-31T23:00:00+00:00' })).toBe('31 Dec 2026 to 31 Jan 2027');
    expect(periodWords({ start_at: 'nonsense', end_at: '2026-11-30T23:00:00+00:00' })).toBe('Not recorded');
  });
  it('the station on screen without a tracking read follows the report: no document is the period, a document is the review, recipients are publish', () => {
    expect(stationOf({ document_version_id: null, recipients: [] } as unknown as Report)).toBe('period');
    expect(stationOf({ document_version_id: 9, recipients: [] } as unknown as Report)).toBe('review');
    expect(stationOf({ document_version_id: 9, recipients: [{}] } as unknown as Report)).toBe('publish');
  });
  it('words are counted by whitespace and an empty section has none', () => {
    expect(wordCount('  Two vendor   risks stay open. ')).toBe(5);
    expect(wordCount('')).toBe(0);
  });
});

describe('four stations: The period, Draft, Review, Publish', () => {
  it('the bar names the four, the current one is the reader’s turn, and each station draws its own page', async () => {
    await open(7109, 'The report as it will read');
    expect(within(bar()).getAllByRole('listitem')).toHaveLength(4);
    for (const name of ['The period', 'Draft', 'Review', 'Publish']) expect(bar().textContent).toContain(name);
    expect(within(bar()).getByText('Your turn')).toBeTruthy();
    expect(within(bar()).getAllByText('Done')).toHaveLength(2);
    // the period is Tola's gathering: read only, nothing to confirm, what the factory does not know reads PSL to confirm
    station(1, /The period/);
    expect(screen.getByText('Tola gathered these records by herself. Nothing to confirm here.')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Lendora Planning portal status' }).textContent).toBe('Status: PSL to confirm');
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getByText('Projects included').nextSibling?.textContent).toBe('5');
    expect(within(receipt).getAllByText('PSL to confirm')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /Use these projects|Confirm|Approve|Save changes/ })).toBeNull();
    // the draft
    station(2, /Draft/);
    expect(screen.getByText(/Tola’s draft · change anything/)).toBeTruthy();
    const draft = screen.getByLabelText('Receipt');
    expect(within(draft).getByText('Sections').nextSibling?.textContent).toBe('6');
    expect(within(draft).getByText('Goes to').nextSibling?.textContent).toBe('CEO');
    // publish: nothing has been sent yet and nothing is claimed
    station(4, /Publish/);
    expect(screen.getByText('Not published')).toBeTruthy();
    expect(screen.queryByText('Received by every recipient')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Send|Skip|Publish and record it)$/ })).toBeNull();
    expect(screen.getByText(/Choosing or skipping a recipient here, or editing a covering note, is PSL to confirm\./)).toBeTruthy();
  });

  it('approving sends one request, and the page moves to Publish only when the re-read shows the decision', async () => {
    await open(7109, 'The report as it will read');
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await sent()).toEqual([{ path: '/api/v1/work/7109/reviews', body: { kind: 'document', expected_revision: 7, case_revision: 12, version_id: 9109, verdict: 'approve', note: '' } }]);
    await screen.findByText('Who receives it');
    expect(within(bar()).getAllByText('Done')).toHaveLength(3);
    station(3, /Review/);
    await screen.findAllByText(/Approved by Ojowa Odunayo/);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
  });

  it('a delivered report: every station is done and readable, past stations change nothing, and receipts are what says it was received', async () => {
    await open(7110, 'Who receives it');
    expect(within(bar()).getAllByText('Done')).toHaveLength(4);
    expect(screen.getAllByText('Received by every recipient').length).toBeGreaterThan(0);
    station(2, /Draft/);
    await screen.findByText(/Tola’s draft · read only/);
    expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull();
    station(3, /Review/);
    expect(screen.getAllByText(/Approved by Ojowa Odunayo/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
    expect(writes()).toHaveLength(0);
  });

  it('while Tola is still drafting, the draft station says so and has nothing to read or press', async () => {
    await open(7111, /Tola is drafting the report/);
    expect(within(bar()).getByText('Working')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Save changes|Approve|Download PDF/ })).toBeNull();
  });

  it('the Tuesday update needs no review: the station is skipped and its page says so', async () => {
    await open(7112, 'Publish the report');
    expect(within(bar()).getByText('Skipped')).toBeTruthy();
    station(3, /Review/);
    expect(screen.getByText(/The Tuesday update needs no review\./)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^(Approve|Return|Refuse)$/ })).toBeNull();
  });
});

describe('the Costing row rules', () => {
  const draft = async () => {
    await open(7109, 'The report as it will read');
    station(2, /Draft/);
    await screen.findByText(/Tola’s draft · change anything/);
  };
  it('a row is label, field, Why? and nothing after it; there are no source chips and no Keep, Edit or Remove buttons', async () => {
    await draft();
    const row = screen.getByRole('textbox', { name: 'Risks' }).closest('.st-row') as HTMLElement;
    expect(row.lastElementChild?.textContent).toBe('Why?');
    expect(row.querySelector('.sl-source__chip, .sl-source')).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Keep|Edit|Remove)\b/ })).toBeNull();
    // a required section cannot be removed, so no × is drawn
    expect(within(row).queryByRole('button', { name: /^Remove/ })).toBeNull();
  });

  it('click into a field to edit it; the Changed tag floats on the field and moves nothing', async () => {
    await draft();
    const field = screen.getByRole('textbox', { name: 'Risks' }) as HTMLTextAreaElement;
    const row = field.closest('.st-row') as HTMLElement;
    const before = [...row.children].map((c) => c.tagName + c.className);
    fireEvent.change(field, { target: { value: 'Three vendor risks stay open.' } });
    expect(field.value).toBe('Three vendor risks stay open.');
    const tag = within(row).getByText(/^Changed · was “Two vendor risks stay open\.”$/);
    expect(tag.className).toBe('st-was');
    expect(tag.closest('.st-row__field')).toBeTruthy();
    // the same three cells, in the same order: the tag is inside the field's own cell
    expect([...row.children].map((c) => c.tagName + c.className)).toEqual(before);
    expect(within(screen.getByLabelText('Receipt')).getByText('Changed by you').nextSibling?.textContent).toBe('1');
    // typing the original back clears the tag
    fireEvent.change(field, { target: { value: 'Two vendor risks stay open.' } });
    expect(within(row).queryByText(/^Changed · was/)).toBeNull();
  });

  it('the summary updates as you change things, and the stylesheet keeps it sticky and only as tall as its content', async () => {
    await draft();
    const receipt = screen.getByLabelText('Receipt');
    const words = Number(within(receipt).getByText('Words').nextSibling?.textContent);
    fireEvent.change(screen.getByRole('textbox', { name: 'Risks' }), { target: { value: 'Two vendor risks stay open and a third was found.' } });
    expect(Number(within(receipt).getByText('Words').nextSibling?.textContent)).toBe(words + 5);
    const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    const rule = /\.sl-receipt \{[^}]*\}/.exec(css)?.[0] ?? '';
    expect(rule).toMatch(/position: sticky/);
    expect(rule).toMatch(/align-self: start/);
    expect(rule).not.toMatch(/(?<![-\w])height: (100%|\d)/);
  });

  it('toggles, steppers and tags are only as wide as their words: the tag and the choice do not stretch', () => {
    const css = readFileSync('src/features/stations/stations.css', 'utf8');
    expect(/\.st-was \{[^}]*\}/.exec(css)?.[0]).toMatch(/position: absolute/);
    expect(/\.st-note \{[^}]*\}/.exec(css)?.[0]).toMatch(/flex: none/);
    expect(/\.st-choices \{[^}]*\}/.exec(css)?.[0]).toMatch(/inline-flex/);
  });

  it('there is room above the confirm bar on a phone: the work page does not end under the sticky buttons', () => {
    const css = readFileSync('src/features/work-item/live/station-layout.css', 'utf8');
    expect(css).toMatch(/\.sl-sticky/);
    expect(css).toMatch(/padding-bottom/);
  });

  it('a section that is not recorded says so on its row and counts as open, never as zero', async () => {
    await draft();
    const row = screen.getByRole('textbox', { name: 'Performance' }).closest('.st-row') as HTMLElement;
    expect(within(row).getByText('Not recorded').className).toBe('st-note');
    expect(within(screen.getByLabelText('Receipt')).getByText('Unknown or not recorded').nextSibling?.textContent).toBe('1');
  });
});

describe('Download PDF on the Review station', () => {
  it('is at the top of the right panel, before the review chain, and prints the report as it will read', async () => {
    const print = vi.fn();
    vi.stubGlobal('print', print);
    await open(7109, 'The report as it will read');
    const receipt = screen.getByLabelText('Receipt');
    const download = within(receipt).getByRole('button', { name: 'Download PDF' });
    // the first thing in the panel's body, ahead of the chain and the reason
    const body = receipt.querySelector('.sl-receipt__body') as HTMLElement;
    expect(body.firstElementChild?.textContent).toBe('The report as it will read');
    expect(download.compareDocumentPosition(within(receipt).getByLabelText('Review')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // the printed page is the report's own sections, headed by the headline, and it is the page the browser prints
    const page = screen.getByLabelText('Monthly leadership report, as it will read');
    expect(within(page).getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(['Headline', 'Delivery health', 'Risks', 'Performance', 'Escalations', 'Critical incidents']);
    expect(page.textContent).toContain('Two vendor risks stay open.');
    expect(page.textContent).toContain('1 Nov to 30 Nov 2026');
    fireEvent.click(download);
    expect(print).toHaveBeenCalledTimes(1);
    const css = readFileSync('src/features/leadership-report/leadership.css', 'utf8');
    expect(css).toMatch(/\.ldr-doc \{ display: none; \}/);
    expect(css).toMatch(/@media print[^]*body:not\(\.shell-check-session\):has\(\.ldr-doc\) \* \{ visibility: hidden/);
  });
  it('is on the Review station only, and not before there is a report to download', async () => {
    await open(7109, 'The report as it will read');
    station(2, /Draft/);
    await screen.findByText(/Tola’s draft/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
    station(4, /Publish/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
    cleanup();
    await open(7111, /Tola is drafting the report/);
    expect(screen.queryByRole('button', { name: 'Download PDF' })).toBeNull();
  });
});

describe('the review decision on the board', () => {
  it('Approve, Return and Refuse sit in the panel; Return and Refuse wait for a reason and say why', async () => {
    await open(7109, 'The report as it will read');
    const receipt = screen.getByLabelText('Receipt');
    expect(within(receipt).getAllByRole('button').map((b) => b.textContent).filter((t) => /^(Download PDF|Approve|Return|Refuse)$/.test(t ?? ''))).toEqual(['Download PDF', 'Approve', 'Return', 'Refuse']);
    expect((within(receipt).getByRole('button', { name: 'Return' }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(receipt).getByText('Write a reason to return or refuse it.')).toBeTruthy();
    fireEvent.change(within(receipt).getByLabelText('Reason, needed only if you return it'), { target: { value: 'Fill in the receipts first.' } });
    fireEvent.click(within(receipt).getByRole('button', { name: 'Return' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect((await sent())[0].body).toMatchObject({ verdict: 'return', note: 'Fill in the receipts first.' });
    // a returned report goes back to Tola: the draft is the current station again, nothing is said as approved
    await screen.findByText(/Tola’s draft|Tola is drafting the report/);
    expect(screen.queryByText(/Approved by/)).toBeNull();
  });
  it('the review chain says who drafted, who must approve and who publishes', async () => {
    await open(7109, 'The report as it will read');
    const chain = within(screen.getByLabelText('Receipt')).getByLabelText('Review');
    const lines = within(chain).getAllByRole('listitem').map((li) => li.textContent);
    expect(lines[0]).toMatch(/^✓TolaDrafted · /);
    expect(lines[1]).toMatch(/^2CEOYour approval is needed$/);
    expect(lines[2]).toMatch(/^3The configured publisherPublishes after approval$/);
  });
});

describe('on a phone', () => {
  it('the bar is the compact one, the work comes before the receipt card, and the decision is in the sticky bar', async () => {
    phoneWidth();
    await open(7109, 'The report as it will read');
    const phoneBar = screen.getByRole('region', { name: 'Stations' });
    expect(within(phoneBar).getByText(/3 of 4/)).toBeTruthy();
    const segs = within(phoneBar).getAllByRole('button', { name: /^Station 0\d/ });
    expect(segs).toHaveLength(4);
    const work = screen.getByRole('region', { name: 'Review' });
    const card = screen.getByLabelText('Receipt');
    expect(work.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(card).getByRole('button', { name: 'Download PDF' })).toBeTruthy();
    const sticky = screen.getByRole('region', { name: 'Your action' });
    expect(within(sticky).getAllByRole('button').map((b) => b.textContent)).toEqual(['Approve', 'Return', 'Refuse']);
    // a segment opens its station
    fireEvent.click(within(phoneBar).getByRole('button', { name: /^Station 02, Draft/ }));
    await screen.findByText(/Tola’s draft/);
  });
  it('the draft fields take 16px text and the segments are tap-sized', () => {
    const rows = readFileSync('src/features/leadership-report/leadership.css', 'utf8');
    expect(rows).toMatch(/\.ldr-area \{ min-height: 88px; font-size: 16px; \}/);
    const css = readFileSync('src/features/stations/stations.css', 'utf8');
    expect(/\.st-phonebar__seg \{[^}]*\}/.exec(css)?.[0]).toMatch(/min-height: 44px/);
  });
});

describe('the read it relies on', () => {
  it('the readback of a delivered report carries the decision and the sections it was approved as', () => {
    const report = readback(7110);
    expect(report.document?.decision).toEqual({ verdict: 'approve', by: 'Ojowa Odunayo', at: '2026-11-26T10:30:00Z' });
    expect(report.document?.sections[0].key).toBe('executive_summary');
  });
});

// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { LineChooser } from '@/features/start-work/LineChooser';
import { FinanceReportDrawer } from '@/features/finance/reports/FinanceReportDrawer';
import { Revenue } from '@/features/finance/reports/Revenue';
import { naira } from '@/features/finance/reports/service';

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => nav }));
const reports = (['accounts','units','receivables','forecast'] as const)
  .map(kind=>({kind,title:'Generate '+kind,description:'For Finance'}));
const reply = (data: unknown) => new Response(JSON.stringify(data), { status:200,headers:{'Content-Type':'application/json'} });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); nav.push.mockReset(); });

it.each(reports)('starts $kind from the existing drawer and opens the saved edition', async choice => {
  const start = vi.fn();
  const {unmount} = render(<LineChooser state={{status:'ready', data:{items:[], report_lines:reports, as_of:''}}}
    onRetry={vi.fn()} onNext={vi.fn()} onReport={start} onClose={vi.fn()} pathname="/" />);
  expect(screen.getAllByRole('radio')).toHaveLength(7);
  fireEvent.click(screen.getByText(choice.title));
  fireEvent.click(screen.getByRole('button',{name:'Next'}));
  expect(start).toHaveBeenCalledWith(choice.kind,choice.title);
  unmount();
  vi.stubGlobal('fetch', async (req: Request) => new URL(req.url).pathname.endsWith('reports') ?
    reply({finance:[{name:'Office',id:'test',sample:true}]}) : reply({reports:[{kind:choice.kind,id:12}]}));
  render(<FinanceReportDrawer kind={choice.kind} title={choice.title} onBack={vi.fn()} onClose={vi.fn()} />);
  const input = await screen.findByLabelText(/Report month|First month in the forecast/);
  fireEvent.change(input,{target:{value:'2026-04'}});
  fireEvent.click(screen.getByRole('button',{name:'Open saved report'}));
  await waitFor(()=>expect(nav.push).toHaveBeenCalledWith('/finance/reports?case=test&period=2026-04&report=12'));
});

it('does not make a tracking request without access', async () => {
  const fetcher=vi.fn(async () => reply({tracking:[]}));
  vi.stubGlobal('fetch',fetcher);
  render(<Revenue />);
  await screen.findByText(/does not have access/);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it.each([0, 1, 2])('describes the pricing gap for %i entries without implying full coverage', async unpriced => {
  vi.stubGlobal('fetch', async (req: Request) => new URL(req.url).pathname.endsWith('reports')
    ? reply({ tracking: [{ id: 'sample', name: 'Finance' }] })
    : reply({ unpriced, units: [], entries: [], generated: null, accepted: null, issued: null, verified: null }));
  render(<Revenue />);
  const notice = (await screen.findByText(/Partial coverage/)).textContent;
  expect(notice).toContain('Read them separately.');
  if (unpriced === 0) expect(notice).not.toContain('still need');
  if (unpriced === 1) expect(notice).toContain('One entry still needs a price.');
  if (unpriced === 2) expect(notice).toContain('2 entries still need prices.');
});

it('keeps negatives, unknown values and large amounts distinct', () => {
  expect(naira('-0.50')).toBe('−₦0.50');
  expect(naira(null)).toBe('Unavailable');
  expect(naira('12345678901234567.12')).toBe('₦12,345,678,901,234,567.12');
});

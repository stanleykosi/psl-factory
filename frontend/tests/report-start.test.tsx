// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { setCsrfToken } from '@/api/client';
import { LineChooser } from '@/features/start-work/LineChooser';
import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';
import type { Line } from '@/features/start-work/types';
import { FinanceReportDrawer } from '@/features/finance/reports/FinanceReportDrawer';
import { Revenue } from '@/features/finance/reports/Revenue';
import { naira } from '@/features/finance/reports/service';
// @ts-expect-error plain ESM module without type declarations
import { startLive } from '../mock/start-live.mjs';

import { pickMonth } from './pickers';

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => nav }));
const reports = (['accounts','units','receivables','forecast'] as const)
  .map(kind=>({kind,title:'Generate '+kind,description:'For Finance'}));
const all = (startLive({method:'get',url:new URL('http://m/api/v1/lines'),persona:'pm'})[1].items as Line[]);
const items = all.filter(line => line.key.startsWith('finance-') || line.key === 'pmo-finance/v1');
const invoice = items.find(line => line.key === 'pmo-finance/v1')!;
const reply = (data: unknown) => new Response(JSON.stringify(data), { status:200,headers:{'Content-Type':'application/json'} });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); nav.push.mockReset(); setCsrfToken(null); });

it.each(reports)('coordinates $kind only on explicit prepare and continues to its workspace', async choice => {
  const start = vi.fn();
  const {unmount} = render(<LineChooser state={{status:'ready', data:{items, report_lines:reports, as_of:''}}}
    onRetry={vi.fn()} onNext={vi.fn()} onReport={start} onClose={vi.fn()} pathname="/" />);
  expect(screen.getAllByRole('radio').map(el=>el.getAttribute('value'))).toEqual([
    'report-accounts','report-units','report-receivables','report-forecast','pmo-finance/v1','report-payments',
  ]);
  expect(screen.getByRole('link',{name:/Describe it to Chidi/})).toBeTruthy();
  fireEvent.click(screen.getByText(choice.title));
  fireEvent.click(screen.getByRole('button',{name:'Next'}));
  expect(start).toHaveBeenCalledWith(choice.kind,choice.title);
  unmount();
  setCsrfToken('test-token');
  const fetcher = vi.fn(async (req: Request) => req.method === 'GET' ?
    reply({finance:[{name:'Office',id:'test',sample:true}]}) : reply({state:'waiting',message:'Missing inputs',edition:null}));
  vi.stubGlobal('fetch',fetcher);
  render(<FinanceReportDrawer kind={choice.kind} title={choice.title} onBack={vi.fn()} onClose={vi.fn()} />);
  await screen.findByRole('button',{name:/Report month|First month in the forecast/});
  pickMonth(/Report month|First month in the forecast/,'2026-04');
  expect(fetcher.mock.calls.map(([request])=>request.method)).toEqual(['GET']);
  expect(screen.queryByText('Open saved report')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Prepare report'}));
  await waitFor(()=>expect(nav.push).toHaveBeenCalledWith('/finance/reports?case=test&period=2026-04&generate='+choice.kind+'&prepare=1'));
  expect(fetcher.mock.calls.map(([request])=>request.method)).toEqual(['GET','POST']);
  expect(new URL(fetcher.mock.calls[1][0].url).pathname).toBe('/api/v1/finance/reports/test/month/2026-04/coordinate/'+choice.kind);
  expect(fetcher.mock.calls[1][0].headers.get('X-CSRFToken')).toBe('test-token');
});

it('opens a current edition returned by the coordinator instead of making another', async () => {
  setCsrfToken('test-token');
  vi.stubGlobal('fetch', async (req:Request) => reply(req.method === 'GET'
    ? {finance:[{name:'Office',id:'test',sample:true}]} : {state:'approved',edition:12,message:'Approved'}));
  render(<FinanceReportDrawer kind="accounts" title="Management accounts" onBack={vi.fn()} onClose={vi.fn()} />);
  await screen.findByRole('button',{name:/Report month/});
  pickMonth(/Report month/,'2026-04');
  fireEvent.click(screen.getByRole('button',{name:'Prepare report'}));
  await waitFor(()=>expect(nav.push).toHaveBeenCalledWith('/finance/reports?case=test&period=2026-04&report=12'));
});

it('removes supporting starts even in search, counts only matches and keeps other departments intact', () => {
  const next = vi.fn(), start = vi.fn();
  render(<LineChooser state={{status:'ready',data:{items:all,report_lines:reports,as_of:''}}}
    onRetry={vi.fn()} onNext={next} onReport={start} onClose={vi.fn()} pathname="/" />);
  expect(screen.getByText('Weekly client report')).toBeTruthy();
  const search = screen.getByRole('searchbox');
  fireEvent.change(search,{target:{value:'invoice'}});
  expect(screen.getByText('LINES YOU CAN START · 2')).toBeTruthy();
  fireEvent.click(screen.getByText('Prepare an invoice'));
  fireEvent.click(screen.getByRole('button',{name:'Next'}));
  expect(next).toHaveBeenCalledWith(invoice);
  fireEvent.change(search,{target:{value:'accounting records'}});
  expect(screen.queryAllByRole('radio')).toHaveLength(0);
  expect((screen.getByRole('button',{name:'Next'}) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(search,{target:{value:'payments'}});
  fireEvent.click(screen.getByText('Review invoices and record payments'));
  fireEvent.click(screen.getByRole('button',{name:'Next'}));
  expect(start).toHaveBeenCalledWith('payments','Review invoices and record payments');
});

it('does not give invoice preparation rights to a reporting user without the line', () => {
  render(<LineChooser state={{status:'ready',data:{items:[],report_lines:reports,as_of:''}}}
    onRetry={vi.fn()} onNext={vi.fn()} onReport={vi.fn()} onClose={vi.fn()} pathname="/" />);
  expect(screen.queryByText('Prepare an invoice')).toBeNull();
});

it('keeps the invoice form open when Escape closes billing coverage and offers a way to check missing billing', async () => {
  const onClose = vi.fn();
  vi.stubGlobal('fetch', async (req: Request) => {
    const {pathname} = new URL(req.url);
    if (pathname.endsWith('/lines')) return reply({items,report_lines:reports,as_of:''});
    if (pathname.endsWith('/projects')) return reply({items:[{case_id:'demo',title:'Test project',case_revision:1}],next_page:null});
    return reply({case_revision:1,items:[],next_before:null});
  });
  render(<StartWorkDrawer caseId="demo" prefill={{line_key:invoice.key,intake:{}}} onClose={onClose} />);
  fireEvent.click(await screen.findByRole('combobox',{name:'Start from'}));
  fireEvent.click(screen.getByRole('option',{name:'A completed milestone'}));
  const coverage = screen.getByRole('combobox',{name:'Billing coverage'});
  fireEvent.click(coverage);
  expect((await screen.findByRole('link',{name:'Review project billing'})).getAttribute('href')).toBe('/projects/demo/money');
  fireEvent.keyDown(coverage,{key:'Escape'});
  expect(coverage.getAttribute('aria-expanded')).toBe('false');
  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByText('Test project')).toBeTruthy();
});

it('starts an invoice from accepted usage with an agreed due date and keeps the form after a missing price', async () => {
  setCsrfToken('test-token');
  const started = vi.fn();
  const sent: unknown[] = [];
  vi.stubGlobal('fetch', async (req:Request) => {
    const url = new URL(req.url);
    if (url.pathname.endsWith('/lines')) return reply({items,report_lines:reports,as_of:''});
    if (url.pathname.endsWith('/projects')) return reply({items:[{case_id:'demo',title:'Test project',case_revision:1}],next_page:null});
    if (url.pathname.endsWith('/work')) {
      sent.push((await req.json()).intake);
      if (sent.length === 1) return new Response(JSON.stringify({code:'setup_required',message:'Check pricing.'}),
        {status:422,headers:{'Content-Type':'application/json'}});
      return reply({work_id:37});
    }
    return reply({case_revision:1,items:url.searchParams.get('field')==='usage_id' ? [{id:52,label:'April usage'}] : [],next_before:null});
  });
  render(<StartWorkDrawer caseId="demo" prefill={{line_key:invoice.key,intake:{}}} onClose={vi.fn()} onStarted={started} />);
  const mode = await screen.findByRole('combobox',{name:'Start from'});
  fireEvent.click(mode);
  fireEvent.click(screen.getByRole('option',{name:'An existing preparation'}));
  fireEvent.change(screen.getByLabelText(/Due date/),{target:{value:'2026-03-01'}});
  fireEvent.click(mode);
  fireEvent.click(screen.getByRole('option',{name:'Accepted service usage'}));
  const due = screen.getByLabelText(/Due date/) as HTMLInputElement;
  expect(due.value).toBe('');
  fireEvent.click(screen.getByRole('combobox',{name:'Accepted usage report'}));
  fireEvent.click(await screen.findByRole('option',{name:'April usage'}));
  fireEvent.change(due,{target:{value:'2026-04-30'}});
  const submit = screen.getByRole('button',{name:'Start invoice'});
  fireEvent.click(submit);
  expect(await screen.findByText(/confirm the service price/)).toBeTruthy();
  expect(started).not.toHaveBeenCalled();
  fireEvent.click(submit);
  await waitFor(()=>expect(started).toHaveBeenCalledWith('37'));
  expect(sent).toEqual(Array(2).fill({mode:'usage',usage_id:52,due_date:'2026-04-30'}));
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
  const notice = (await screen.findByText(/Partial coverage/)).closest('.psl-callout')!.textContent!;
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

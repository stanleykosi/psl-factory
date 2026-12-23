// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, render as plainRender, type RenderResult } from '@testing-library/react';
import type { ReactElement } from 'react';
import { ToastProvider } from '@/components';
import { afterEach, expect, it, vi } from 'vitest';
import { ReportReader } from '@/features/finance/reports/ReportReader';
import { Generate } from '@/features/finance/reports/Generate';
import { setCsrfToken } from '@/api/client';
const render = (ui: ReactElement): RenderResult => plainRender(ui, { wrapper: ToastProvider });

const reply = (data:unknown) => new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
afterEach(()=>{cleanup();vi.unstubAllGlobals();setCsrfToken(null);});

it('opens the prepared edition from the worker without starting a second calculation',async()=>{
  const open=vi.fn();
  const methods:string[]=[];
  vi.stubGlobal('fetch',async (req:Request)=>{
    methods.push(req.method);
    return reply(req.url.includes('/coordinate/') ?
      {state:'draft',edition:41,revision:2,priority:[],message:'Ready'} :
      {pin:'p',inputs:[],checks:[]});
  });
  render(<Generate monitor scope="test" period="2026-01" kind="accounts" prior={0} submitted={false} open={open}/>);
  await waitFor(()=>expect(open).toHaveBeenCalledWith(41));
  expect(methods.every(method=>method==='GET')).toBe(true);
});

it('directs the preparer to the missing record in context and keeps manual upload optional',async()=>{
  vi.stubGlobal('fetch',async (req:Request)=>reply(req.url.includes('/coordinate/') ?
    {state:'waiting',edition:null,revision:2,priority:['pay'],message:'Waiting for payroll'} :
    {pin:'p',inputs:[{source:'pay',title:'Staff costs from HR',columns:['amount'],gaps:['January is missing'],
      help:'Staff totals',version:0,status:'missing'}],checks:[]}));
  render(<Generate monitor scope="test" period="2026-01" kind="units" prior={0} submitted={false} open={vi.fn()}/>);
  expect(await screen.findByText('Waiting for payroll')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Check staff costs from hr'}));
  expect(await screen.findByText('Download column headings')).toBeTruthy();
  expect(screen.queryByText('Generate draft')).toBeNull();
});

it.each(['accounts','units','receivables','forecast'] as const)('generates %s from verified input versions',async kind=>{
  const open=vi.fn();
  setCsrfToken('synthetic-csrf');
  const calls:unknown[]=[];
  vi.stubGlobal('fetch',async (r:Request)=>{
    if(r.method==='POST'){
      expect(r.headers.get('X-CSRFToken')).toBe('synthetic-csrf');
      calls.push(await r.json());
      return reply({id:93});
    }
    return reply({pin:'v2',checks:[],inputs:[{title:'Bank accounts',source:'banks',version:2,count:1,status:'received',gaps:[]}]});
  });
  render(<Generate scope="test" period="2026-01" kind={kind} prior={64} submitted={false} open={open}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Generate draft'}));
  await waitFor(()=>expect(open).toHaveBeenCalledWith(93));
  expect(screen.getByText('1 record · Version 2')).toBeTruthy();
  expect(calls).toEqual([{prior:'64',pin:'v2'}]);
});

it('carries only the reviewed invoice selection and coverage into receivables', async()=>{
  setCsrfToken('synthetic-csrf');
  const writes:unknown[]=[];
  vi.stubGlobal('fetch', async(r:Request)=>{
    if(r.method==='POST'){
      expect(r.headers.get('X-CSRFToken')).toBe('synthetic-csrf');
      expect(r.url.endsWith('/invoice-register')).toBe(true);
      writes.push(await r.json());
      return reply({added:1,confirmed:true,version:3});
    }
    if(r.url.endsWith('/invoice-register')) return reply({
      prior:'12',payments:'0',linked:0,can_confirm:true,confirmed:false,before:null,
      items:['ready','overlap','linked'].map((state,i)=>({
        state, id:i+51, numbered:true, number:'PSL-INV-2026-000'+(i+1),pin:'a'.repeat(64),project:'Test project',customer:'Sample',
        currency:'NGN',date:'2026-01-10',due:'2026-01-28',amount:'2150.00',
      })),
    });
    return reply({pin:'x',register:true,checks:[],inputs:[
      {title:'Invoices',source:'bills',version:2,count:1,status:'received',gaps:[]},
      {title:'Payments',source:'settlements',version:0,columns:['date'],gaps:['Check payments'],status:'missing'},
    ]});
  });
  render(<Generate scope="test" period="2026-01" kind="receivables" prior={0} submitted={false} open={vi.fn()}/>);
  fireEvent.click(await screen.findByText(/Use issued invoices/));
  fireEvent.click(await screen.findByRole('checkbox',{name:'PSL-INV-2026-0001'}));
  expect(screen.getByText('Already included')).toBeTruthy();
  expect(screen.queryByRole('checkbox',{name:'PSL-INV-2026-0002'})).toBeNull();
  const add=screen.getByRole('button',{name:'Add selected invoices'}) as HTMLButtonElement;
  expect(add.disabled).toBe(true);
  fireEvent.click(screen.getByRole('checkbox',{name:/All payments/}));
  fireEvent.click(screen.getByRole('checkbox',{name:/I checked the invoice list/}));
  fireEvent.click(add);
  expect(await screen.findByText(/One invoice added/)).toBeTruthy();
  expect(writes).toEqual([{prior:'12',payments:'0',checked:true,all_recorded:true,
    items:[{id:51,pin:'a'.repeat(64)}]}]);
});

it('explains the missing file before any report exists',async ()=>{
  vi.stubGlobal('fetch',async ()=>reply({pin:'v1',checks:[],inputs:[
    {title:'Sales earned',source:'sales',version:0,columns:['date','reference'],status:'missing',gaps:['Supply January.']},
  ]}));
  render(<Generate scope="test" period="2026-01" kind="accounts" prior={0} submitted={false} open={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button',{name:'Add sales earned'}));
  expect(screen.getByText('Download column headings').getAttribute('href')).toContain('date%2Creference');
  expect((screen.getByRole('button',{name:'Generate draft'}) as HTMLButtonElement).disabled).toBe(true);
});

it('does not restart an in-flight poll when the board replaces the open callback', async () => {
  let polls = 0;
  let finish!: (r: Response) => void;
  vi.stubGlobal('fetch', async (req: Request) => {
    if (!req.url.includes('/coordinate/')) return reply({ pin: 'p', inputs: [], checks: [] });
    polls++;
    return new Promise<Response>(resolve => { finish = resolve; });
  });
  const args = { monitor: true, scope: 'test', period: '2026-01', kind: 'accounts' as const, prior: 0, submitted: false };
  const old = vi.fn(), latest = vi.fn();
  const view = render(<Generate {...args} open={old} />);
  await waitFor(() => expect(polls).toBe(1));
  view.rerender(<Generate {...args} open={latest} />);
  finish(reply({ state: 'draft', edition: 41, revision: 2, priority: [], message: 'Ready' }));
  await waitFor(() => expect(latest).toHaveBeenCalledWith(41));
  expect(old).not.toHaveBeenCalled();
  expect(polls).toBe(1);
});

it.each([{ id: 41, period: '2025-12' }, { id: 42, period: '2026-01' }])('hides a mismatched report edition %j', async row => {
  vi.stubGlobal('fetch', async () => reply({ ...row, case_id: 'test', name: 'Private figures' }));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  await screen.findByText(/does not match the selected month/);
  expect(screen.queryByText(/Private figures|Update records or workbook|Download Finance copy/)).toBeNull();
});

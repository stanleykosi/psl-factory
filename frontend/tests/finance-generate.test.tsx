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

it.each([[true,0],[undefined,1]])('offers no retry after a press that made no draft (pressed %s)',async(pressed,buttons)=>{
  vi.stubGlobal('fetch',async (req:Request)=>reply(req.url.includes('/coordinate/') ?
    {state:'failed',edition:null,revision:2,priority:[],message:'No draft was made.',pressed} :
    {pin:'p',inputs:[],checks:[]}));
  render(<Generate monitor scope="test" period="2026-01" kind="accounts" prior={0} submitted={false} open={vi.fn()}/>);
  expect(await screen.findByText(/No draft was made\./)).toBeTruthy();
  expect(screen.queryAllByRole('button',{name:'Retry preparation'})).toHaveLength(buttons);
});

it('directs the preparer to the missing record in context and keeps manual upload optional',async()=>{
  vi.stubGlobal('fetch',async (req:Request)=>reply(req.url.includes('/coordinate/') ?
    {state:'waiting',edition:null,revision:2,priority:['pay'],message:'Waiting for payroll'} :
    {pin:'p',inputs:[{source:'pay',title:'Staff costs from HR',columns:['amount'],gaps:['January is missing'],
      help:'Staff totals',version:0,status:'missing'}],checks:[]}));
  render(<Generate monitor scope="test" period="2026-01" kind="units" prior={0} submitted={false} open={vi.fn()}/>);
  expect(await screen.findByText('Waiting for payroll')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Check staff costs from HR'}));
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
  expect(screen.getAllByText('Issued 10 Jan 2026 · Due 28 Jan 2026')).toHaveLength(3);
  expect(screen.getByText(/up to the end of January 2026/)).toBeTruthy();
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

it('opens a report with what is not in yet, and an empty figure says which kind of empty it is',async()=>{
  const figure=(key:string,label:string,amount:string|null,gap='',note?:string)=>({key,section:'Income statement',label,amount,gap,sources:['books'],support:false,...(note?{note}:{})});
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state:'submitted',stale:false,current:true,pin:'p',pending:1,checks:[],allowed:['returned','approved'],approve_as:'provisional',actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,
    hold:'',
    not_in:[{key:'pay',what:'HR’s payroll',instead:'Staff costs are the total QuickBooks has recorded.',who:'HR'}],
    figures:[figure('staff','Staff costs','-200','','Total from QuickBooks, split not in yet'),
      figure('cash','Cash from operations',null,'Not in yet · waiting for the cash adjustments'),
      figure('profit','Profit',null,'Can’t be worked out yet · waiting for HR’s payroll')]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByText('What’s not in yet')).toBeTruthy();
  expect(screen.getByText('HR supplies it')).toBeTruthy();
  const text=()=>document.body.textContent ?? '';
  expect(text()).toContain('Total from QuickBooks, split not in yet');
  expect(text()).toContain('Not in yet · waiting for the cash adjustments');
  expect(screen.getByText('Not in yet')).toBeTruthy();
  expect(screen.getByText('Can’t be worked out yet')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Approve as provisional'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Approve this version'})).toBeNull();
  expect(text()).toContain('Approving signs this version as provisional');
});

it.each([[true,'Provisional'],[false,'Approved']])('calls an approved version provisional only when it was signed with gaps (%s)',async(gaps,word)=>{
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state:'approved',stale:false,current:true,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],reviews:[],versions:[],activity:null,preparation_steps:null,
    not_in:gaps?[{key:'pay',what:'HR’s payroll',instead:'Total from the books.',who:'HR'}]:[],figures:[],
    history:[{action:'approved',note:'Checked',at:'2026-12-23T10:00:00Z',key:'',actor:1}],...(gaps?{provisional:true}:{})}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  await screen.findByText('Review history');
  expect(screen.getAllByText(word as string).length).toBeGreaterThan(0);
  expect(screen.queryAllByText('Approved as provisional').length).toBe(gaps?1:0);
  expect(screen.queryByText('What’s not in yet') !== null).toBe(gaps);
});

it.each([
  ['approved',true,'This report stays as approved. There are newer figures or records, and a new version can be prepared.'],
  ['approved',false,'This report stays as approved. A newer version of it has been prepared.'],
  ['draft',true,'There is a newer version or newer records. Check the current report before relying on these figures.'],
])('says what newer figures mean for a %s report (current: %s)',async(state,current,words)=>{
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state,stale:true,current,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,not_in:[],figures:[]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByText(words)).toBeTruthy();
});

it('says why a draft fell behind and what to do',async()=>{
  const behind = 'QuickBooks’ figures for January 2026 changed since this version. They were read again on 2 February 2026. Make an updated version to use them.';
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state:'draft',stale:true,current:true,behind,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,not_in:[],figures:[]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByText(behind)).toBeTruthy();
});

it('lists the accounts whose quiet months count as nothing',async()=>{
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state:'draft',stale:false,current:true,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,
    hold:'',not_in:[],figures:[],no_postings:[{account:'4020 Made-up fees',months:'June to November 2026'}]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByText('1 account had months with no postings in the books')).toBeTruthy();
  expect(screen.getByText('4020 Made-up fees · June to November 2026')).toBeTruthy();
});

it('says what the earlier months take from the reported month',async()=>{
  const notes = ['January to October 2026 use November 2026’s business units.','Shared costs for January to October 2026 are divided with November 2026’s percentages.'];
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-11',name:'Business-unit report',title:'Business-unit report',kind:'units',version:1,
    state:'draft',stale:false,current:true,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,
    hold:'',not_in:[],figures:[],month_notes:notes}));
  render(<ReportReader scope="test" period="2026-11" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByText(notes[0]!)).toBeTruthy();
  expect(screen.getByText(notes[1]!)).toBeTruthy();
});

it.each([['Management accounts 2026-01.xlsx',false],['Auditors copy.xlsx',true]])('heads the review with the report and month, not a made file name (%s)',async(name,shown)=>{
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name,title:'Management accounts',kind:'accounts',version:1,
    state:'draft',stale:false,current:true,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,
    hold:'',not_in:[],figures:[]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect(await screen.findByRole('heading',{name:'Management accounts, January 2026'})).toBeTruthy();
  expect(screen.getByText(shown ? 'Version 1 · Auditors copy.xlsx' : 'Version 1')).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/2026-01/);
});

it('asks nobody to send a draft that cannot be sent, and links to the ledger checks',async()=>{
  const behind = 'QuickBooks’ figures for January 2026 changed since this version. Check the new figures first, under Ledger checks, then make an updated version.';
  vi.stubGlobal('fetch',async()=>reply({id:41,case_id:'test',period:'2026-01',name:'Management accounts',title:'Management accounts',kind:'accounts',version:1,
    state:'draft',stale:true,current:true,behind,pin:'p',pending:0,checks:[],allowed:[],actions:[],files:[],sheets:[],history:[],reviews:[],versions:[],activity:null,preparation_steps:null,not_in:[],figures:[]}));
  render(<ReportReader scope="test" period="2026-01" edition={41} reload={vi.fn()} replace={vi.fn()} />);
  expect((await screen.findByRole('link',{name:'Go to Ledger checks'})).getAttribute('href')).toBe('#mh-inputs');
  expect(screen.queryByText('Check the figures and send this version for Finance Lead review.')).toBeNull();
});

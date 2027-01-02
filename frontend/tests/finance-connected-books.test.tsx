// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, render as plainRender, type RenderResult } from '@testing-library/react';
import type { ReactElement } from 'react';
import { ToastProvider } from '@/components';
import { afterEach, expect, it, vi } from 'vitest';
import { Generate } from '@/features/finance/reports/Generate';
import { setCsrfToken } from '@/api/client';
const render = (ui: ReactElement): RenderResult => plainRender(ui, { wrapper: ToastProvider });

const reply=(data:unknown)=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
afterEach(()=>{cleanup();vi.unstubAllGlobals();setCsrfToken(null);});
const props={scope:'case',period:'2026-02',prior:0,submitted:false,open:vi.fn()};
const inputs=[{source:'banks',title:'Available opening cash',prior:'0',version:0,status:'missing',gaps:[]}];
const books={state:'ready',complete:true,pin:'latest',message:'Last month checked',amounts:[],
  schedules:[{source:'banks',title:'Available opening cash',guidance:'Use spendable balances only.',accepted:false}],
  rows:[{ref:'a'.repeat(24),source:'banks',category:'Bank',number:'300',name:'Operating account',months:[],
    closing:'150.00',opening:null,unit:'',code:'',reused:false,options:[]}],
  guidance:[{source:'plan',message:'Future receipts need a date.'}]};

it('re-reads the sources when the background check completes and saves only the chosen account',async()=>{
  setCsrfToken('test');
  let reads=0;
  const writes:unknown[]=[];
  vi.stubGlobal('fetch',async(req:Request)=>{
    if(req.url.includes('/coordinate/')) return reply({state:'waiting',revision:2,priority:['banks'],message:'Ready to check'});
    if(req.method==='POST') {
      writes.push([new URL(req.url).pathname,await req.json()]);
      return reply({id:5,version:1});
    }
    reads++;
    return reply({inputs,checks:[],books:reads===1 ? {state:'pending',message:'Checking records'} : books});
  });
  render(<Generate {...props} kind="forecast" monitor />);
  fireEvent.click(await screen.findByText(/Available opening cash · Review accounts/i));
  expect(screen.getByText('Closing ₦150.00')).toBeTruthy();
  const confirm=screen.getByRole('button',{name:'Confirm available opening cash'}) as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText('Use this balance'));
  fireEvent.change(screen.getByLabelText('What did you check?'),{target:{value:'Opening statement'}});
  fireEvent.click(screen.getByLabelText(/I have checked/));
  expect(writes).toEqual([]);
  fireEvent.click(confirm);
  await waitFor(()=>expect(writes).toEqual([['/api/v1/finance/reports/case/month/2026-02/ledger/forecast',
    {pin:'latest',prior:'0',source:'banks',confirmed:true,note:'Opening statement',
      selection:[{ref:'a'.repeat(24),code:'',unit:''}]}]]));
  expect(await screen.findByText(/confirmed from the books/)).toBeTruthy();
});

it('keeps a partial month read-only and never chooses an account simply because it exists',async()=>{
  vi.stubGlobal('fetch',async()=>reply({inputs,checks:[],books:{...books,complete:false}}));
  render(<Generate {...props} kind="forecast"/>);
  fireEvent.click(await screen.findByText(/Available opening cash · Review accounts/i));
  expect((screen.getByLabelText('Use this balance') as HTMLInputElement).checked).toBe(false);
  expect(screen.queryByRole('button',{name:'Confirm available opening cash'})).toBeNull();
  expect(screen.getByText(/Wait until the period closes/)).toBeTruthy();
});

it('compares posted income by line without adding it to customer sales or treating a blank as zero',async()=>{
  const income_lines=[
    {title:'BaaS',code:'baas',notes:9,template:90,posted:'150.00',earned:'145.00',difference:'5.00'},
    {title:'Maintenance',code:'maintenance',notes:12,template:null,posted:null,earned:'30.00',difference:null},
  ];
  vi.stubGlobal('fetch',async()=>reply({inputs:[],checks:[],books:{...books,has_layout:true,income_lines,schedules:[]}}));
  render(<Generate {...props} kind="accounts"/>);
  fireEvent.click(await screen.findByText('See what Chidi found'));
  expect(screen.getByText('Check ₦5.00')).toBeTruthy();
  expect(screen.getByText('Unconfirmed')).toBeTruthy();
  expect(screen.queryByText(/Notes 1–4/)).toBeNull();
  expect(screen.queryByText('₦295.00')).toBeNull();
});

it('says months, days and departments as people do',async()=>{
  const staff=[{source:'staff',title:'Staff costs from HR',prior:'0',version:0,status:'missing',gaps:[]}];
  vi.stubGlobal('fetch',async()=>reply({inputs:staff,checks:[],books:{...books,schedules:[],rows:[],guidance:[],observed:'2026-03-02T03:21:47Z',
    message:'Checked 141 trial balance accounts through 2026-02-28.'}}));
  render(<Generate {...props} kind="accounts"/>);
  expect(await screen.findByText('Records for February 2026')).toBeTruthy();
  expect(screen.getByText('Checked 2 Mar 2026 · 04:21 WAT')).toBeTruthy();
  expect(screen.getByText('Checked 141 trial balance accounts through 28 Feb 2026.')).toBeTruthy();
  expect(screen.getByRole('button',{name:'Add staff costs from HR'})).toBeTruthy();
});

const postedSales = {
  ...books, has_layout:true, schedules:[],
  sales_review:{pin:'sales-proof',count:23,carried:4,accepted:false,message:'Check these 23 entries.',
    products:['lending','it'],units:['Bank','IT Services']},
};
const salesInput = [{...inputs[0],source:'sales',title:'Sales earned',version:2,prior:'50',status:'received'}];

it('asks for sales descriptions only by choice and holds confirmation during the month',async()=>{
  const sales=[{...salesInput[0],version:0,prior:'0',status:'missing'}];
  vi.stubGlobal('fetch',async()=>reply({inputs:sales,checks:[],books:{...postedSales,complete:false}}));
  render(<Generate {...props} kind="units"/>);
  fireEvent.click(await screen.findByText(/Sales by customer and unit · 23 entries/i));
  expect(screen.getByText('Check these 23 entries.')).toBeTruthy();
  expect(screen.getByText('Review posted sales or add a file')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Check sales earned'})).toBeNull();
  expect(screen.queryByText('Received')).toBeNull();
  const include=screen.getByLabelText(/Include the sales descriptions/) as HTMLInputElement;
  expect(include.checked).toBe(false);
  fireEvent.click(include);
  expect(screen.getByText(/Keep this file in Finance/)).toBeTruthy();
  expect(screen.getByRole('button',{name:'Download sales for review'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Confirm sales breakdown'})).toBeNull();
  expect(screen.getByText(/Refresh the books after month end/)).toBeTruthy();
});

it('requires a sales file, supporting note and explicit review before replacing the shared version',async()=>{
  vi.stubGlobal('fetch',async()=>reply({inputs:salesInput,checks:[],books:postedSales}));
  render(<Generate {...props} kind="accounts"/>);
  fireEvent.click(await screen.findByText(/Sales by customer and unit/i));
  const accept=screen.getByRole('button',{name:'Confirm sales breakdown'}) as HTMLButtonElement;
  expect(accept.disabled).toBe(true);
  const check=screen.getByLabelText(/I checked the customers/) as HTMLInputElement;
  expect(check.disabled).toBe(true);
  expect(screen.getByText(/replaces sales version 2/)).toBeTruthy();
  const file=new File(['reviewed'], 'checked.xlsx',{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  const upload=check.closest('section')!.querySelector('input[type="file"]')!;
  fireEvent.change(upload,{target:{files:[file]}});
  await waitFor(()=>expect(check.disabled).toBe(false));
  fireEvent.click(check);
  expect(accept.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Review note or supporting record'),{target:{value:'Checked evidence'}});
  expect(accept.disabled).toBe(false);
});

it('refreshes the books in place after approval and prepares a changed draft only on request',async()=>{
  setCsrfToken('test');
  const writes:unknown[]=[];
  const open=vi.fn();
  let views=0;
  vi.stubGlobal('fetch',async(req:Request)=>{
    if(req.url.includes('/coordinate/')) {
      if (req.method==='POST') {
        writes.push(await req.json());
        return reply({state:'queued',revision:5,edition:null,priority:[],message:'Checking inputs'});
      }
      return reply({state:writes.length===1?'approved':'draft',revision:6,
        edition:writes.length===1?48:49,priority:[],message:'Finished'});
    }
    views++;
    return reply({inputs:[{...inputs[0],version:2,prior:'29',count:1,status:'received'}],checks:[],
      corrects:'48',books:{...books,message:views===1?'Earlier reading':'Refreshed reading'}});
  });
  render(<Generate {...props} prior={48} open={open} kind="forecast"/>);
  expect(await screen.findByText(/The signed copy stays in report history/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Refresh books'}));
  expect(await screen.findByText('Refreshed reading')).toBeTruthy();
  expect(open).not.toHaveBeenCalled();
  expect(writes).toEqual([{refresh_books:true,corrects:'48'}]);
  fireEvent.click(screen.getByRole('button',{name:'Prepare corrected draft'}));
  await waitFor(()=>expect(open).toHaveBeenCalledWith(49));
  expect(writes).toEqual([{refresh_books:true,corrects:'48'},{corrects:'48'}]);
});

it('rejects a correction in a tab that no longer points to the signed report',async()=>{
  vi.stubGlobal('fetch',async()=>reply({inputs,checks:[],books,corrects:'71'}));
  render(<Generate {...props} prior={70} kind="forecast"/>);
  expect(await screen.findByText(/The approved version changed/)).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Prepare corrected draft'})).toBeNull();
});

it('keeps ordinary file intake available without a connection or grant',async()=>{
  vi.stubGlobal('fetch',async()=>reply({inputs,checks:[]}));
  render(<Generate {...props} kind="forecast"/>);
  expect(await screen.findByText('File needed')).toBeTruthy();
  expect(screen.queryByText('Connected books')).toBeNull();
});

const balance = (ref:string, name:string, extra:object) => ({ref:ref.repeat(24),source:'position',category:'Other Asset',number:'',name,
  months:[],closing:'10.00',opening:'0.00',opening_basis:'',opening_words:'',unit:'',code:'other_assets',reused:false,
  options:['other_assets','bank'],comparison:'',journal:null,...extra});
const position = (rows:object[]) => ({...books,rows,guidance:[],
  schedules:[{source:'position',title:'Opening and closing balances',guidance:'Review the accounts.',accepted:false}]});
const positionInputs=[{...inputs[0],source:'position',title:'Opening and closing balances'}];

it('lists accounts with no report line first with a count, and labels an opening QuickBooks did not list',async()=>{
  const rows=[balance('a','Placed account',{opening_basis:'opening_not_listed',opening_words:'Not in QuickBooks at the start of the year'}),
    balance('b','Unplaced account',{code:''})];
  vi.stubGlobal('fetch',async()=>reply({inputs:positionInputs,checks:[],books:position(rows)}));
  render(<Generate {...props} kind="accounts"/>);
  fireEvent.click(await screen.findByText(/Review accounts · 1 with no report line/));
  expect(screen.getByText(/1 account has no report line. It is listed first/)).toBeTruthy();
  expect(screen.getByText('1 account still needs a report line.')).toBeTruthy();
  expect(screen.getByLabelText('I have checked these accounts and any differences for February 2026.')).toBeTruthy();
  const names=screen.getAllByText(/^(Unplaced|Placed) account$/).map(e=>e.textContent);
  expect(names).toEqual(['Unplaced account','Placed account']);
  expect(screen.getByText('Opening ₦0.00 · Not in QuickBooks at the start of the year')).toBeTruthy();
});

it('holds the balance schedule and says why when a balance is not in',async()=>{
  const why='QuickBooks lists no opening balance, so this is not counted as ₦0 because the opening balances it does list do not add up to zero.';
  const rows=[balance('a','Held account',{opening:null,opening_words:why}),balance('b','No closing account',{closing:null})];
  vi.stubGlobal('fetch',async()=>reply({inputs:positionInputs,checks:[],books:position(rows)}));
  render(<Generate {...props} kind="accounts"/>);
  fireEvent.click(await screen.findByText(/Opening and closing balances · Review accounts/));
  expect(screen.getByText('Opening not in yet. '+why)).toBeTruthy();
  expect(screen.getByText(/Closing not in yet/)).toBeTruthy();
  expect(screen.getByText('Held until every balance is in.')).toBeTruthy();
  expect((screen.getByRole('button',{name:'Confirm opening and closing balances'}) as HTMLButtonElement).disabled).toBe(true);
});

it('says beside a month that it had no postings in QuickBooks',async()=>{
  const row={ref:'c'.repeat(24),source:'costs',category:'Expense',number:'502',name:'Made-up rent',months:['5.00','0.00'],
    months_words:['','No postings in QuickBooks this month'],closing:'5.00',opening:null,unit:'Company',code:'rent',reused:false,
    options:['rent'],comparison:'',journal:null};
  vi.stubGlobal('fetch',async()=>reply({inputs:[{...inputs[0],source:'costs',title:'Costs'}],checks:[],
    books:{...books,rows:[row],guidance:[],schedules:[{source:'costs',title:'Costs',guidance:'Review them.',accepted:false}]}}));
  render(<Generate {...props} kind="accounts"/>);
  fireEvent.click(await screen.findByText(/Review accounts/));
  expect(screen.getByText('February · ₦0.00 · No postings in QuickBooks this month')).toBeTruthy();
  expect(screen.getByText('January · ₦5.00')).toBeTruthy();
});

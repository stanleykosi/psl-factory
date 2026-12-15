// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Generate } from '@/features/finance/reports/Generate';
import { setCsrfToken } from '@/api/client';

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

it('explains the missing file before any report exists',async ()=>{
  vi.stubGlobal('fetch',async ()=>reply({pin:'v1',checks:[],inputs:[
    {title:'Sales earned',source:'sales',version:0,columns:['date','reference'],status:'missing',gaps:['Supply January.']},
  ]}));
  render(<Generate scope="test" period="2026-01" kind="accounts" prior={0} submitted={false} open={vi.fn()} />);
  fireEvent.click(await screen.findByText('Sales earned'));
  expect(screen.getByText('Download column headings').getAttribute('href')).toContain('date%2Creference');
  expect((screen.getByRole('button',{name:'Generate draft'}) as HTMLButtonElement).disabled).toBe(true);
});

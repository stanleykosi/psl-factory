// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { Generate } from '@/features/finance/reports/Generate';
import { setCsrfToken } from '@/api/client';

const reply = (data:unknown) => new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
afterEach(()=>{cleanup();vi.unstubAllGlobals();setCsrfToken(null);});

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

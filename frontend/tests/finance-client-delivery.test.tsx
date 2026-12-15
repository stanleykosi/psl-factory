// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { LiveInvoice } from '@/api/types';
import { ClientDelivery } from '@/features/finance/invoice-document/ClientDelivery';

const post = vi.hoisted(()=>vi.fn());
vi.mock('@/api/client',()=>({ liveApi:{POST:post},csrfHeader:{},call:(value:unknown)=>value }));
afterEach(()=>{ cleanup();post.mockReset(); });

const delivery: NonNullable<NonNullable<LiveInvoice['printable']>['delivery']> = {
  revision:'e'.repeat(64),copy:false,configured:true,address:'sales@example.test',recipient:'Training',latest:null,
};
function show(change:Partial<typeof delivery>={},editable=true) {
  const invoice = {
    id:7,version:1,reference:'TRAINING',currency:'NGN',amount:'3225.00',owed:'3225.00',paid:'0',
    issue_id:5,issued_at:'2026-12-04T09:00:00Z',preparation_id:1,delivery_id:4,delivered_at:'2026-12-04T09:10:00Z',
    corrections_url:'/corrections',payments_url:null,
    document:{customer:'Example',stage:'usage',service:'API',stage_label:'Usage',milestone:null,period_from:'2026-11',
      period_to:'2026-11',due_date:'2026-12-20',customer_address:null,customer_legal_name:null,contract_total:null},
    printable:{pdf:true,hold:null,number:'PSL-INV-2026-0001',replaces:null,amounts:{basis:'itemised',net:'3000',tax:'225'},
      delivery:editable ? {...delivery,...change} : null},
  } satisfies LiveInvoice;
  const reload = vi.fn().mockResolvedValue(undefined);
  render(<ClientDelivery invoice={invoice} caseId="sample" reload={reload} />);
  return reload;
}

it('keeps register delivery separate and confirms the exact numbered bill and contact',async()=>{
  const refresh = show();
  expect(screen.getByText(/No client send/)).toBeTruthy();
  expect(screen.getByRole('link',{name:'Download PDF'}).getAttribute('href')).toBe('/api/v1/projects/sample/billing-invoices/7/pdf');
  fireEvent.click(screen.getByRole('button',{name:'Email invoice'}));
  const dialog = within(await screen.findByRole('alertdialog'));
  expect(dialog.getByText(/PSL-INV-2026-0001 · ₦3,225.00/)).toBeTruthy();
  expect(dialog.getByText(/sales@example.test/)).toBeTruthy();
  expect(post).not.toHaveBeenCalled();
  post.mockResolvedValue({id:4,status:'sent',copy:false});
  fireEvent.click(dialog.getByRole('button',{name:'Email invoice'}));
  await screen.findByText('Client delivery recorded.');
  expect(post).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][1].body).toEqual({action:'email',revision:delivery.revision});
  expect(refresh).toHaveBeenCalledTimes(1);
});

it('prevents delivery dates before issue without calling the server',()=>{
  show();
  fireEvent.click(screen.getByRole('button',{name:/Record a send outside/}));
  fireEvent.change(screen.getByLabelText('Sent to'),{target:{value:'Demo customer'}});
  const day=screen.getByLabelText('Date sent');
  expect(day.getAttribute('min')).toBe('2026-12-04');
  fireEvent.change(day,{target:{value:'2026-12-03'}});
  expect(screen.getByText('Enter the issue date or later.')).toBeTruthy();
  expect((screen.getByRole('button',{name:'Record delivery'}) as HTMLButtonElement).disabled).toBe(true);
  expect(post).not.toHaveBeenCalled();
});

it('offers the approved PDF but no send to a read-only viewer',()=>{
  show({},false);
  expect(screen.getByRole('link',{name:'Download PDF'})).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByText(/sales@example.test/)).toBeNull();
});

it('requires a mailbox check after an uncertain send and never posts another email',async()=>{
  show({latest:{id:1,status:'unknown',copy:false,how:'email',recipient:'Training',address:'sales@example.test',date:'2026-12-04'}});
  expect(screen.queryByRole('button',{name:'Email invoice'})).toBeNull();
  expect(screen.queryByText(/Record a send/)).toBeNull();
  const button=screen.getByRole('button',{name:'Confirm it was sent'});
  expect((button as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Mailbox evidence'),{target:{value:'Matched the original message.'}});
  post.mockResolvedValue({id:1,status:'sent',copy:false});
  fireEvent.click(button);
  await screen.findByText('Client delivery recorded.');
  expect(post.mock.calls[0][1].body).toEqual({action:'reconcile',send_id:1,sent:true,note:'Matched the original message.'});
});

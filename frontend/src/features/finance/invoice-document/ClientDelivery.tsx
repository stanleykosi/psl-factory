'use client';

import { useRef, useState } from 'react';
import { ApiError } from '@/api/errors';
import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';
import type { LiveInvoice } from '@/api/types';
import { Button, DateField, Dialog, formatDate, Select, TextField } from '@/components';
import { documentModel } from './model';
import { today } from '../calendar';

type Command = operations['invoice_dispatch_dispatch']['requestBody']['content']['application/json'];
type Method = Extract<Command,{action:'record'}>['how'];
const methods: Record<Method,string> = {
  by_hand:'By hand',email:'Email',portal:'Client portal',whatsapp:'WhatsApp',courier:'Courier',other:'Other',
};

export function ClientDelivery({caseId,invoice,reload,onDenied}:{
  caseId:string; invoice:LiveInvoice; reload:()=>Promise<void>; onDenied?: (error: ApiError) => void;
}) {
  const [dialog,setDialog] = useState(false);
  const [method,setMethod] = useState<Method>('email');
  const [busy,setBusy] = useState(false);
  const lock = useRef(false);
  const [notice,setNotice] = useState('');
  const [manual,setManual] = useState(false);
  const [note,setNote] = useState('');
  const [address,setAddress] = useState('');
  const [recipient,setRecipient] = useState('');
  const [day,setDay] = useState('');
  const [uncertain,setUncertain] = useState(false);
  const info = invoice.printable;
  if (!info?.pdf && !info?.delivery) return null;
  const delivery = info.delivery;
  const last = delivery?.latest;
  const model = documentModel(invoice);
  const issued = invoice.issued_at ? new Date(invoice.issued_at) : null;
  const earliest = issued && Number.isFinite(issued.getTime()) ? today(issued) : undefined;
  const latest = today();
  const dateError = day && earliest && day < earliest ? 'Enter the issue date or later.'
    : day > latest ? 'The delivery date cannot be in the future.' : '';
  const name = delivery?.copy ? 'copy' : 'invoice';
  const locked = busy || uncertain;
  const check = async () => {
    setBusy(true);
    try {
      await reload();
      setUncertain(false);
      setNotice('');
    } catch {
      setNotice('Could not refresh delivery. Check again before sending.');
    } finally { setBusy(false); }
  };
  const submit = async (body:Command) => {
    if (lock.current || locked) return;
    lock.current = true;
    setBusy(true);
    setNotice('');
    try {
      const result = await call(liveApi.POST('/api/v1/projects/{case_id}/billing-invoices/{invoice_id}/send',{
        params:{path:{case_id:caseId,invoice_id:invoice.id},...csrfHeader},body,
      }));
      setNotice(result.status==='sent' ? 'Client delivery recorded.' : result.status==='failed'
        ? 'The invoice was not sent. Check the contact and mail settings.'
        : 'Check the mailbox before sending anything else.');
      await reload();
      setManual(false);
      setNote('');
    } catch (error) {
      if (error instanceof ApiError && [401, 403, 404].includes(error.status) && error.kind !== 'csrf' && onDenied) {
        onDenied(error);
        return;
      }
      // A lost reply can follow a successful send. Never post a second time automatically.
      setUncertain(true);
      setNotice((error instanceof Error ? error.message+' ' : '')+'Check the latest delivery record before continuing.');
    } finally {
      setDialog(false);
      lock.current = false;
      setBusy(false);
    }
  };
  return <section className="invdoc-send" aria-label="Client delivery">
    <div className="invdoc-toolbar">
      <strong>Client delivery</strong>
      {info.pdf && <a className="psl-link cmp-target" href={`/api/v1/projects/${caseId}/billing-invoices/${invoice.id}/pdf`}>Download {delivery?.copy ? 'copy' : 'PDF'}</a>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {last && <p>Latest delivery · {methods[last.how]} · {last.recipient} {last.address} · {formatDate(last.date)} · {{sent:'Sent',unknown:'Check mailbox',pending:'Sending',failed:'Not sent'}[last.status]}</p>}
    {delivery && !last && <p>Issued in the PSL register. No client send has been recorded.</p>}
    {last?.status==='pending' && <p>Waiting for the mail server. Refresh to check the result before sending another copy.</p>}
    {(uncertain || last?.status==='pending') && <Button kind="secondary" disabled={busy} onClick={()=>void check()}>Refresh delivery</Button>}
    {delivery && !uncertain && last?.status==='unknown' && <>
      <p>Check Sent mail for this invoice number and address. Record what you found before trying again.</p>
      <TextField label="Mailbox evidence" value={note} maxLength={300} onChange={e=>setNote(e.target.value)} />
      <div className="invdoc-toolbar">{[true,false].map(sent=>
        <Button key={String(sent)} kind="secondary" disabled={busy || !note.trim()}
          onClick={()=>void submit({action:'reconcile',send_id:last.id,sent,note})}>
          {sent ? 'Confirm it was sent' : 'Confirm it was not sent'}
        </Button>)}</div>
    </>}
    {info.pdf && delivery && !uncertain && last?.status!=='unknown' && last?.status!=='pending' && <>
      {delivery.configured && delivery.address
        ? <div className="invdoc-toolbar"><Button kind="primary" disabled={busy} onClick={()=>setDialog(true)}>Email {name}</Button>
          <span>{delivery.recipient} · {delivery.address}</span></div>
        : <p>{delivery.address ? 'Email delivery needs setup.' : 'There is no confirmed billing email.'} Download the PDF and record delivery after sending.</p>}
      <Button kind="secondary" disabled={busy} onClick={()=>setManual(!manual)}>{manual ? 'Close form' : 'Record a send outside PSL Factory'}</Button>
      {manual && <form className="invdoc-toolbar" onSubmit={e=>{
        e.preventDefault();
        if (!day || dateError || !recipient.trim() || busy) return;
        void submit({action:'record',revision:delivery.revision,how:method,recipient,address,date:day});
      }}>
        <Select label="Sent by" placeholder="Choose how you sent the invoice" value={method} onChange={v=>setMethod(v as Method)}
          options={Object.entries(methods).map(([value,label])=>({value,label}))} />
        <TextField label="Sent to" value={recipient} maxLength={160} onChange={e=>setRecipient(e.target.value)} />
        <TextField label="Address or portal reference" value={address} maxLength={300} onChange={e=>setAddress(e.target.value)} />
        <DateField label="Date sent" value={day} onChange={setDay} unavailable={iso => earliest && iso < earliest ? 'Enter the issue date or later.' : latest && iso > latest ? 'The delivery date cannot be in the future.' : undefined} />
        {dateError && <p role="alert">{dateError}</p>}
        <Button type="submit" disabled={busy || !recipient.trim() || !day || !!dateError}>Record delivery</Button>
      </form>}
      {dialog && <Dialog title={`Email this ${name}?`} actionLabel={`Email ${name}`} cancelLabel="Cancel" busy={busy}
        onCancel={()=>setDialog(false)} onAction={()=>void submit({action:'email',revision:delivery.revision})}>
        <p>{model.reference} · {model.total} · {model.customer}</p>
        <p>Send the PDF to {delivery.recipient} at {delivery.address}.</p>
        {delivery.copy && <p>The PDF will be marked as a copy of the original invoice.</p>}
      </Dialog>}
    </>}
  </section>;
}

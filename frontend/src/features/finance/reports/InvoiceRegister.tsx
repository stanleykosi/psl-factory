'use client';

import { useCallback, useState } from 'react';
import { Button, Checkbox } from '@/components';
import { errorText, invoiceRegister, linkInvoices, naira, useData, type RegisterPage } from './service';

type Props = { scope:string; period:string; disabled:boolean; saved:(text:string)=>void };
type Row = RegisterPage['items'][number];

const status = {
  linked:'Already included',
  overlap:'Check the matching entry in your file before adding this invoice.',
  review:'Check the customer, due date and gross naira amount before using this invoice.',
  ready:'',
};

function Page({scope,period,disabled,saved,before,move}:Props & { before?:number; move:(cursor?:number)=>void }) {
  const load = useCallback(()=>invoiceRegister(scope,period,before),[scope,period,before]);
  const { data, error } = useData(load);
  const [chosen,setChosen] = useState<Row[]>([]);
  const [checked,setChecked] = useState(false);
  const [recorded,setRecorded] = useState(false);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Checking the invoice register…</p>;

  const locked = disabled || busy;
  const confirm = data.can_confirm && (chosen.length>0 || (data.linked>0 && !data.confirmed));
  function toggle(row:Row) {
    setChecked(false);
    setRecorded(false);
    setChosen(was=>was.includes(row) ? was.filter(i=>i!==row) : [...was,row]);
  }
  async function save(list:RegisterPage) {
    if (locked || !checked || (!chosen.length && !recorded)) return;
    setBusy(true);
    setNotice('');
    try {
      const result = await linkInvoices(scope,period,{
        prior:list.prior, payments:list.payments, checked, all_recorded:recorded,
        items:chosen.map(({id,pin})=>({id,pin})),
      });
      const count = result.added === 1 ? 'One invoice added.' : result.added+' invoices added.';
      saved((result.added ? count+' ' : '')+(result.confirmed ?
        'Confirmed recorded payments and corrections for this list.' :
        'Check payments and corrections for any other bills.'));
    } catch (e) {
      setNotice(errorText(e));
      setChecked(false);
      setBusy(false);
    }
  }
  return <div className="fr-account-review">
    <p>Choose the invoices that belong in the report through {period}. Applied payments and approved corrections
      follow each invoice. Keep other opening balances and bills in your file.</p>
    <div className="fr-account-list">
      {data.items.map(row=><div className="fr-account-row" key={row.id}>
        <div className="fr-account-meta">
          <strong>{row.customer}</strong>
          <div>{row.project}</div>
          <small>Issued {row.date} · {row.due ? 'Due '+row.due : 'Due date missing'}</small>
        </div>
        <div className="fr-account-choice">
          {row.state==='ready'
            ? <Checkbox label={row.number} disabled={locked} checked={chosen.includes(row)} onChange={()=>toggle(row)} />
            : <span>{row.number}</span>}
          <strong>{row.currency==='NGN'?naira(row.amount):row.currency+' '+row.amount}</strong>
          {!row.numbered && <small>Original invoice reference</small>}
          {row.state!=='ready' && <small>{status[row.state]}</small>}
        </div>
      </div>)}
      {!data.items.length && <p>No issued invoices found for this period.</p>}
    </div>
    <div className="fr-actions">
      {before && <Button kind="secondary" disabled={locked || !!chosen.length} onClick={()=>move()}>Latest invoices</Button>}
      {data.before && <Button kind="secondary" disabled={locked || !!chosen.length}
        onClick={()=>move(data.before ?? undefined)}>Older invoices</Button>}
    </div>
    {chosen.length>0 && data.before && <small>Add the selected invoices before opening older ones.</small>}
    {confirm && <Checkbox disabled={locked} checked={recorded} onChange={()=>{setRecorded(v=>!v);setChecked(false);}}
      label="All payments and corrections for this list are recorded here. I have no separate adjustments to add." />}
    {data.confirmed && !chosen.length && <p>Payment coverage confirmed for this list.</p>}
    {(!!chosen.length || recorded) && <>
      <Checkbox label="I checked the invoice list for this period." disabled={locked}
        checked={checked} onChange={()=>setChecked(v=>!v)} />
      <Button kind="secondary" disabled={locked || !checked} onClick={()=>void save(data)}>
        {busy?'Saving…':chosen.length?'Add selected invoices':'Confirm payment coverage'}
      </Button>
    </>}
    {notice && <p role="alert">{notice}</p>}
  </div>;
}

export function InvoiceRegister(props:Props) {
  const [before,setBefore] = useState<number>();
  const [open,setOpen] = useState(false);
  return <section className="fr-books-schedule" aria-label="Issued invoices">
    <Button kind="bare" disabled={props.disabled} aria-expanded={open} onClick={()=>setOpen(v=>!v)}>
      <strong>Use issued invoices</strong><span>{open?'Close −':'Choose from the register +'}</span>
    </Button>
    {open && <Page key={before??'first'} {...props} before={before} move={setBefore} />}
  </section>;
}

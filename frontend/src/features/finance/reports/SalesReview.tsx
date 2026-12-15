'use client';

import { useState } from 'react';
import { Button, Checkbox, FileUpload, TextField } from '@/components';
import { confirmSales, downloadSales, errorText, type Books, type Source } from './service';

type Props = {
  scope: string; period: string; kind: 'accounts'|'units';
  review: NonNullable<Books['sales_review']>; source: Source; complete: boolean; corrects?:string;
  disabled: boolean; saved: (message: string)=>void;
};

export function SalesReview({scope,period,kind,review,source,complete,corrects,disabled,saved}:Props) {
  const [open,setOpen] = useState(false);
  const [descriptions,setDescriptions] = useState(false);
  const [file,setFile] = useState<File>();
  const [confirmed,setConfirmed] = useState(false);
  const [note,setNote] = useState('');
  const [busy,setBusy] = useState<'download'|'confirm'>();
  const [error,setError] = useState('');
  const locked = disabled || !!busy;
  const ready = file && confirmed && note.trim() && !locked && complete;

  function change(next?:File) {
    setFile(next);
    setConfirmed(false);
    setError('');
  }
  async function perform(action:'download'|'confirm') {
    if (locked) return;
    setBusy(action);
    setError('');
    try {
      if (action==='download') {
        await downloadSales(scope,period,kind,review.pin,descriptions);
      } else if (ready && file) {
        const accepted = await confirmSales(scope,period,kind,review.pin,source.prior,note.trim(),file,corrects);
        saved('Sales breakdown checked and saved as version '+accepted.version+'. Both reports use this version.');
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(undefined);
    }
  }

  return <section className="fr-books-schedule" aria-label="Sales from the books">
    <Button kind="bare" aria-expanded={open} onClick={()=>setOpen(v=>!v)}>
      <strong>Sales by customer and unit</strong>
      <span>{review.accepted ? 'Confirmed' : review.count ? review.count+' entries' : 'Check coverage'} {open?'−':'+'}</span>
    </Button>
    {open && <div className="fr-account-review">
      <p>{review.message}</p>
      {review.count>0 && <>
        <strong>1. Get the sales sheet</strong>
        <p>It includes the journal, date, report line and signed amount for each sale since January.
          Review columns F to K. Choose the product and unit from the lists in the sheet.</p>
        <Checkbox label="Include the sales descriptions from the books in my private copy"
          checked={descriptions} disabled={locked} onChange={()=>setDescriptions(v=>!v)} />
        {descriptions && <small>Keep this file in Finance. Descriptions are checked again at download and left out of the saved sales records.</small>}
        <Button kind="secondary" disabled={locked} onClick={()=>void perform('download')}>
          {busy==='download'?'Getting sales…':'Download sales for review'}
        </Button>
        <strong>2. Check sales and corrections</strong>
        <p>Fill in the customer, product and unit. Confirm the date earned. To split a posting, copy its row and
          divide the amount in Share NGN. Keep the original sign. The shares must add up to the posted amount.</p>
        <details>
          <summary>Products, units and service records</summary>
          <p>Use one of these product codes for each share.</p>
          <p>{review.products.join(', ')}</p>
          <p>Choose from {review.units.join(', ')}.</p>
          <p>Enter a checked activity reference only if it supports that exact share. Leave it empty otherwise.
            If an activity belongs to a different team, put the approval reference in column M.
            Use the separate sales file for adjustments that belong to a different month.</p>
        </details>
        {complete ? <>
          <strong>3. Confirm the breakdown</strong>
          <FileUpload label="Completed sales sheet" accept={['.xlsx']} pending={!!busy} maxBytes={5242880}
            state={file ? {status:'uploaded',name:file.name,size:file.size}:{status:'empty'}}
            onFile={f=>change(f)} onRemove={()=>change()} />
          {!!source.version && <p>Confirmation replaces sales version {source.version} for both management accounts and business-unit financials.</p>}
          <TextField label="Review note or supporting record" value={note} maxLength={800} disabled={locked}
            onChange={e=>setNote(e.target.value)} />
          <Checkbox label="I checked the customers, units, dates earned and corrections for all postings."
            checked={confirmed} disabled={locked || !file} onChange={()=>setConfirmed(v=>!v)} />
          <Button kind="secondary" disabled={!ready} onClick={()=>void perform('confirm')}>
            {busy==='confirm'?'Checking sales…':'Confirm sales breakdown'}
          </Button>
        </> : <p>Use this sheet for preparation. Refresh the books after month end before confirming sales.</p>}
      </>}
      {error && <p role="alert">{error}</p>}
    </div>}
  </section>;
}

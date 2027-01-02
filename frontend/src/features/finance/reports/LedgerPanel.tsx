'use client';

import { useState } from 'react';
import { Button, Callout, Checkbox, Disclosure, FileUpload, formatDate, formatDateTime, Panel, Select, Table, Tag, TextField } from '@/components';
import { confirmBooks, installLayout, errorText, naira, type Books, type LedgerApproval, type Kind, type Source } from './service';
import { SalesReview } from './SalesReview';
import { midSentence, monthName } from './words';
import './ledger.css';

type Account = NonNullable<Books['rows']>[number];
type Schedule = NonNullable<Books['schedules']>[number];
type Pick = LedgerApproval['selection'][number];
type Props = {
  scope:string; period:string; kind:Kind; inputs:Source[]; books:Books; corrects?:string;
  disabled:boolean; checking:boolean; refresh:()=>Promise<void>; saved:(message:string)=>void;
};
const groups:Record<string,string> = {
  capital:'Share capital', premium:'Share premium', other_assets:'Other assets', bank:'Bank balances', placements:'Placements and investments',
  retained:'Retained earnings', directors_balance:'Directors’ balances', payroll:'Staff costs · check against HR totals',
  baas_cost:'BaaS cost', finance_charge:'Finance charges', exchange_gain:'Foreign exchange gain',
  associates:'Investments in associates', intangibles:'Intangible assets', revaluation:'Revaluation',
};
const label = (code:string) => groups[code] ?? (code.charAt(0).toUpperCase()+code.slice(1)).replaceAll('_',' ');
const needsUnit = (code:string) => code && !['payroll','tax','other_income','exchange_gain','revaluation'].includes(code);
const keyFor = (row:Account)=>[row.number,row.name].filter(Boolean).join(' · ');

function Details({row}:{row:Account}) {
  const differences=row.comparison==='different';
  return <div className="fr-account-meta">
    <strong>{keyFor(row)}</strong>
    <small>{row.category}{row.reused ? ' · Previous choice' : ''}</small>
    {differences && <Tag tone="waiting">Differs from the April workbook</Tag>}
    {row.category==='Long Term Liability' && (row.options.includes('capital') || row.options.includes('premium')) &&
      <Callout kind="warning" announce={false}>The books show debt. The workbook shows equity. Check the evidence and record your choice below.</Callout>}
    {row.comparison==='matches' && <small>Agrees with April</small>}
    <div className="fr-account-figures">
      {row.opening_words ? <span>{row.opening!==null ? `Opening ${naira(row.opening)} · ` : 'Opening not in yet. '}{row.opening_words}</span>
        : row.opening!==null && <span>Opening {naira(row.opening)}</span>}
      {row.closing!==null ? <span>Closing {naira(row.closing)}</span>
        : row.source==='position' && <span>Closing not in yet. The books list no closing balance, and it is never counted as ₦0.</span>}
    </div>
    {(row.months.length>0 || row.journal) && <Disclosure summary={row.months.length ? 'Monthly figures' : 'Journal lines'}>
      {row.months.map((amount,i)=><div key={i}>{new Intl.DateTimeFormat('en',{month:'long',timeZone:'UTC'}).format(Date.UTC(2000,i,1))} · {naira(amount)}{row.months_words?.[i] ? ` · ${row.months_words[i]}` : ''}</div>)}
      {row.journal && <div>{row.journal.entries} journal lines · Debits {naira(row.journal.debits)} · Credits {naira(row.journal.credits)}</div>}
    </Disclosure>}
  </div>;
}

function Review({books,schedule,scope,period,kind,disabled,input,saved,corrects}:Props & {schedule:Schedule;input:Source}) {
  const classify = schedule.source==='position' || schedule.source==='costs';
  const items = (books.rows ?? []).filter(a=>a.source===schedule.source);
  const [choices,setChoices]=useState<Record<string,Pick>>(()=>Object.fromEntries(items
    .filter(a=>classify || a.reused).map(a=>[a.ref,{ref:a.ref,code:a.code,unit:a.unit}])));
  const [note,setNote]=useState('');
  const [checked,setChecked]=useState(false);
  const [working,setWorking]=useState(false);
  const [limit,setLimit]=useState(12);
  const [notice,setNotice]=useState('');
  const [filter,setFilter]=useState('');
  const [incomplete,setIncomplete]=useState(false);
  const busy=disabled || working;
  const month=new Date(`${period}-01T00:00:00Z`).toLocaleDateString('en-GB',{month:'long',year:'numeric',timeZone:'UTC'});
  const update = (ref:string,choice?:Pick)=>{
    const next = {...choices};
    if (choice) next[ref]=choice; else delete next[ref];
    setChoices(next);setChecked(false);setNotice('');
  };
  const missing=(row:Account)=>{
    const choice=choices[row.ref];
    return classify && (!choice?.code || (schedule.source==='costs' && needsUnit(choice.code) && !choice.unit));
  };
  const remaining=items.filter(missing).length;
  // Accounts that arrived without a choice go first, so they are not buried in a long list. The order then stays put while choosing.
  const [first]=useState(()=>new Set(items.filter(a=>classify && (!a.code || (schedule.source==='costs' && needsUnit(a.code) && !a.unit))).map(a=>a.ref)));
  const ordered=[...items].sort((a,b)=>Number(first.has(b.ref))-Number(first.has(a.ref)));
  const unplaced=classify ? items.filter(a=>!choices[a.ref]?.code).length : 0;
  const held=schedule.source==='position' ? items.filter(a=>a.opening===null || a.closing===null).length : 0;
  const visible=ordered.filter(a=>(!incomplete || missing(a)) && keyFor(a).toLowerCase().includes(filter.trim().toLowerCase()));
  const submit=async()=>{
    if (busy || !books.pin || remaining || held || !checked || !note.trim()) return;
    setWorking(true);setNotice('');
    try {
      const row=await confirmBooks(scope,period,kind,{pin:books.pin,prior:input.prior,confirmed:checked,
        source:schedule.source,note:note.trim(),selection:Object.values(choices),...(corrects ? {corrects} : {})});
      saved(schedule.title+' confirmed from the books · Version '+row.version+'.');
    } catch(e){setNotice(errorText(e));setWorking(false);}
  };
  return <div className="fr-account-review">
    <p>{schedule.guidance}</p>
    {!items.length ? <p>No matching accounts were returned. Supply a reviewed file below.</p> : <>
      {unplaced>0 && <strong>{unplaced===1 ? '1 account has' : unplaced+' accounts have'} no report line. {unplaced===1 ? 'It is' : 'They are'} listed first.</strong>}
      {held>0 && <Callout kind="warning" announce={false}>{held===1 ? '1 account has' : held+' accounts have'} a balance that is not in yet, so these balances cannot be confirmed. Each one says which below.</Callout>}
      <div className="fr-fields">
        <TextField label="Find an account" value={filter} onChange={e=>setFilter(e.target.value)} />
        {classify && <Checkbox label={'Only incomplete ('+remaining+')'} checked={incomplete} onChange={e=>setIncomplete(e.target.checked)} />}
      </div>
      <small>Amounts use the signs in the trial balance. Credits appear as negative.</small>
      {schedule.source==='costs' && <small>Staff costs come from the HR file. Shared expenses need a monthly share for each team.</small>}
      <div className="fr-account-list" role="region" aria-label={schedule.title}>
        {visible.slice(0,limit).map(row=>{
          const choice=choices[row.ref];
          return <div className="fr-account-row" key={row.ref}>
            <Details row={row} />
            <div className="fr-account-choice">
              {classify ? <>
                <Select label={'Report line for '+keyFor(row)} hideLabel disabled={busy} value={choice.code}
                  placeholder="Choose a report line" options={row.options.map(c=>({value:c,label:label(c)}))}
                  onChange={code=>update(row.ref,{...choice,code,unit:''})} />
                {schedule.source==='costs' && needsUnit(choice.code) && <Select label={'Business unit for '+keyFor(row)}
                  hideLabel placeholder="Choose a business unit" disabled={busy} value={choice.unit}
                  onChange={unit=>update(row.ref,{...choice,unit})}
                  options={[...new Set(['BaaS','IT Services','SaaS','Bank','Company','@shared',row.unit].filter(Boolean))]
                    .map(u=>({value:u,label:u==='@shared'?'Shared expense':u==='Bank'?'Core Banking':u}))} />}
              </> : <Checkbox label="Use this balance" checked={!!choice} disabled={busy}
                onChange={e=>update(row.ref,e.target.checked?{ref:row.ref,code:'',unit:''}:undefined)} />}
            </div>
          </div>;
        })}
        {!visible.length && <p>No accounts match this filter.</p>}
        {visible.length>limit && <Button kind="secondary" onClick={()=>setLimit(n=>n+12)}>
          Show more accounts · {visible.length-limit} remaining</Button>}
      </div>
      {books.complete ? <>
        <p>{classify ? !remaining && 'All accounts have a report line.'
          : Object.keys(choices).length+' of '+items.length+' accounts selected.'} {input.version>0 &&
            'Confirming replaces version '+input.version+' for this period. The previous version stays in the history.'}</p>
        <TextField label="What did you check?" value={note} disabled={busy} onChange={e=>{setNote(e.target.value.slice(0,800));setChecked(false);}} />
        <Checkbox label={'I have checked these accounts and any differences for '+month+'.'} disabled={busy}
          checked={checked} onChange={e=>setChecked(e.target.checked)} />
        {notice && <Callout kind="problem">{notice}</Callout>}
        <div className="fr-account-confirm">
          <Button kind="primary" disabled={busy || !checked || !!remaining || !!held || !note.trim() || !Object.keys(choices).length}
            onClick={()=>void submit()}>{working ? 'Saving…' : 'Confirm '+midSentence(schedule.title)}</Button>
          {!working && <small>{[
            held ? 'Held until every balance is in.' : '',
            remaining ? (remaining===1 ? '1 account still needs ' : remaining+' accounts still need ')+
              (unplaced===remaining ? 'a report line.' : 'a report line or business unit.') : '',
            !held && !remaining ? !Object.keys(choices).length ? 'Select at least one account.'
              : !note.trim() || !checked ? 'Say what you checked and tick the box.' : '' : '',
          ].filter(Boolean).join(' ')}</small>}
        </div>
      </> : <p>Wait until the period closes to confirm these accounts.</p>}
    </>}
  </div>;
}

function Reference({scope,disabled,saved}:Props) {
  const [file,setFile]=useState<File>();
  const [working,setWorking]=useState(false);
  const [error,setError]=useState('');
  const update=async()=>{
    if (!file || working || disabled) return;
    setWorking(true);setError('');
    try {
      await installLayout(scope,file);
      saved('April workbook matched. Review the suggested lines before using them.');
    } catch(e){setError(errorText(e));setWorking(false);}
  };
  return <Disclosure summary="Match account numbers to the April 2026 workbook">
    <div className="fr-stack"><p>Use the original management accounts once. We keep the account matches for comparison. The figures in the file do not replace the books.</p>
    <FileUpload label="Management accounts" accept={['.xlsx']} pending={working} maxBytes={5242880}
      state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}}
      onFile={f=>{setFile(f);setError('');}} onRemove={()=>setFile(undefined)} />
    {error && <Callout kind="problem">{error}</Callout>}
    <Button kind="secondary" disabled={!file || working || disabled} onClick={()=>void update()}>Match accounts</Button></div>
  </Disclosure>;
}

export function LedgerPanel(props:Props) {
  const {books,inputs,kind,disabled,checking,refresh}=props;
  const income=books.rows?.filter(r=>!r.source) ?? [];
  const ready=books.state==='ready';
  const sales=inputs.find(row=>row.source==='sales');
  return <Panel head={<span className="fr-head">Connected books
      <Button kind="secondary" disabled={checking || disabled} onClick={()=>void refresh()}>
        {checking ? 'Checking…' : ready ? 'Refresh books' : 'Check books'}</Button></span>} headingLevel={3}>
    <div className="fr-stack">
    {books.observed && <small>Checked {formatDateTime(books.observed)}</small>}
    <Callout kind={books.state==='failed'?'problem':'info'} announce={false}>{books.message.replace(/\b\d{4}-\d{2}-\d{2}\b/g,day=>formatDate(day))}</Callout>
    {ready && <>
      <small>This is a read-only check. Confirmed schedules are saved in Finance. Nothing is posted back.</small>
      <Disclosure summary="See what Chidi found">
        <div className="fr-stack">
        {books.summaries?.map(m=><p key={m}>{m}</p>)}
        {!!books.amounts?.length && <div className="fr-books-table">
          <strong>Posted amounts before Finance adjustments</strong>
          <Table caption="Posted amounts before Finance adjustments" rows={books.amounts}
            rowKey={r=>r.month} empty="No monthly figures are available."
            columns={[
              {key:'month',header:'Month',cell:r=><>{monthName(r.month)}{r.note && <><br /><small>{r.note}</small></>}</>},
              {key:'sales',header:'Sales',num:true,cell:r=>naira(r.sales)},
              {key:'profit',header:'Net result',num:true,cell:r=>naira(r.profit)},
            ]} />
        </div>}
        {!!books.income_lines?.length && <div className="fr-books-table">
          <strong>Sales by report line · {monthName(props.period)}</strong>
          <p>The April reference links account numbers to the sales lines. Compare the postings with customer records.
            The two amounts are never added together.</p>
          <Table caption="Posted sales compared with customer records" rows={books.income_lines}
            rowKey={r=>r.code} empty="No linked income accounts."
            columns={[
              {key:'name',header:'Report line',cell:r=><>{r.title}{!r.template && <small> · No account match</small>}</>},
              {key:'posted',header:'Posted',num:true,cell:r=>naira(r.posted)},
              {key:'earned',header:'Customer records',num:true,cell:r=>naira(r.earned)},
              {key:'gap',header:'Posted less records',num:true,cell:r=>r.difference === null
                ? 'Unconfirmed' : r.difference === '0.00' ? 'Agrees' : <strong>Check {naira(r.difference)}</strong>},
            ]} />
        </div>}
        {!!income.length && <Disclosure summary={`Income accounts · ${income.length}`}>
          <p>Credits appear as negative amounts. These totals check the sales records. They are never added twice.</p>
          {income.map(row=><Details key={row.ref} row={row} />)}
        </Disclosure>}
        </div>
      </Disclosure>
      {(kind==='accounts'||kind==='units') && !books.has_layout && <Reference {...props} />}
      {(kind==='accounts'||kind==='units') && sales && books.sales_review &&
        <SalesReview key={books.sales_review.pin} scope={props.scope} period={props.period} kind={kind} source={sales}
          review={books.sales_review} corrects={props.corrects} disabled={disabled||checking} saved={props.saved} complete={!!books.complete} />}
      {books.schedules?.map(s=>{
        const input=inputs.find(i=>i.source===s.source);
        if (!input) return null;
        const noLine=s.accepted || !['position','costs'].includes(s.source) ? 0
          : (books.rows ?? []).filter(r=>r.source===s.source && !r.code).length;
        return <Disclosure key={s.source} summary={<>{s.title} · {s.accepted?'Confirmed':'Review accounts'}{noLine>0 && ` · ${noLine} with no report line`}</>}>
          <Review {...props} disabled={disabled||checking} schedule={s} input={input} />
        </Disclosure>;
      })}
      {books.guidance?.some(g=>!books.schedules?.some(s=>s.source===g.source)) && <Disclosure summary="What else is needed?">
        {books.guidance.filter(g=>!books.schedules?.some(s=>s.source===g.source)).map(g=>
          <p key={g.source}><b>{inputs.find(s=>s.source===g.source)?.title}</b> · {g.message}</p>)}
      </Disclosure>}
    </>}
    </div>
  </Panel>;
}

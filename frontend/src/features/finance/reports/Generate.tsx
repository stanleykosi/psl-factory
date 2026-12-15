'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { LedgerPanel } from './LedgerPanel';
import { InvoiceRegister } from './InvoiceRegister';
import { Button, Checkbox, FileUpload } from '@/components';
import { coordinate, progress, readiness, receive, generate, errorText, naira, useData, type Kind, type Source, type Preparation } from './service';

type Props = { scope:string; period:string; kind:Kind; prior:number; submitted:boolean; open:(id:number)=>void; monitor?:boolean };

const guidance:Record<string,string> = {
  sales:'Use earned sales by customer. Match a reviewed service reference or provide quantity and price.',
  costs:'Supply expenses and other income from the ledger.',
  pay:'Ask HR for staff totals by unit. A staff list alone has no pay amounts.',
  split:'Supply the approved share for each team using a shared cost.',
  position:'Use opening and month-end account balances, including bank accounts.',
  cash:'Include cash movements and adjustments for items that did not move cash.',
  budget:'Use the approved monthly targets for the year.',
  bills:'Include opening debts and invoices. Use the Factory invoice number for issued bills already here.',
  settlements:'Match receipts and corrections to invoices. Factory allocations are read automatically for linked bills.',
  control:'Supply the independent customer debt balance from the ledger.',
  banks:'Use the amount available in each bank account on the first day.',
  plan:'Use expected dates and amounts. Linked invoices need the previous month’s approved receivables.',
};

export function Generate(props:Props) {
  const [cycle,setCycle] = useState(0);
  const [message,setMessage] = useState('');
  return <InputList key={cycle} {...props} message={message} refresh={text=>{setMessage(text); setCycle(v=>v+1);}} />;
}

function InputList({ scope,period,kind,prior,submitted,open,message,refresh,monitor }:Props & {
  message:string; refresh:(message:string)=>void
}) {
  const load = useCallback(()=>readiness(scope,period,kind),[scope,period,kind]);
  const { data,error,reload } = useData(load);
  const seen = useRef('');
  const rechecking = useRef(false);
  const [watch,setWatch] = useState(monitor);
  const [working,setWorking] = useState(false);
  const [notice,setNotice] = useState('');
  const [source,setSource] = useState<Source>();
  const [file,setFile] = useState<File>();
  const [attested,setAttested] = useState(false);
  const [job,setJob] = useState<Preparation>();
  const [retry,setRetry] = useState(0);
  useEffect(()=>{
    if (!watch || file || working) return;
    let cancelled = false;
    let timer:ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const result = await progress(scope,period,kind);
        if (cancelled) return;
        if (rechecking.current && result.state==='approved' && result.edition===prior) {
          rechecking.current=false;
          setWatch(false); setJob(undefined); reload();
          setNotice('The approved copy is unchanged. Check the status of the books below.');
          return;
        }
        setJob(result);
        const completed = result.state==='waiting' || result.state==='failed';
        const marker = [scope,period,kind,result.revision,result.state].join('/');
        if (completed && seen.current !== marker) {
          seen.current=marker;
          reload();
        }
        if (result.edition) { open(result.edition); return; }
        if (result.state==='queued' || result.state==='running' || result.state==='waiting') {
          timer=setTimeout(()=>void poll(),result.state==='waiting' ? 15000 : 3000);
        }
      } catch (e) { if (!cancelled) setNotice(errorText(e)); }
    };
    void poll();
    return ()=>{cancelled=true;clearTimeout(timer);};
  },[scope,period,kind,prior,watch,file,working,open,retry,reload]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Finding records for this period…</p>;
  const corrects=data.corrects;
  if (corrects && corrects!==String(prior)) return <p role="alert">The approved version changed. Reopen the report.</p>;
  const ready = data.inputs.filter(item=>item.status==='received').length;
  const missing = data.inputs.filter(item=>item.status!=='received');
  const first = missing.find(item=>item.source===job?.priority[0]) ?? missing[0];
  const automatic = watch && !['failed','returned','idle'].includes(job?.state??'');
  const busy = job?.state==='running' || job?.state==='queued';
  const postedSales = data.books?.state==='ready' && !!data.books.sales_review?.count;
  const accountsFor = (s:Source) => (s.source==='sales' && postedSales) || data.books?.schedules?.some(r=>r.source===s.source);
  const suggestion = data.books?.guidance?.find(r=>r.source===first?.source)?.message;
  const register = kind==='receivables' && data.register;
  const fromRegister = register && (first?.source==='bills' || first?.source==='settlements');
  const issues = data.checks.filter(c=>!c.passed && !data.inputs.some(s=>s.gaps.includes(c.action)));
  const update = async () => {
    if (!file || !source || !attested || working) return;
    setWorking(true); setNotice('');
    try {
      const saved = await receive(scope,period,source,file);
      refresh(source.title+' saved as version '+saved.version+'.');
    } catch (e) { setNotice(errorText(e)); setWorking(false); }
  };
  const request = async (booksOnly=false) => {
    if (working || busy) return;
    setWorking(true); setNotice('');
    try {
      const result=await coordinate(scope,period,kind,booksOnly,corrects);
      if (result.edition) { open(result.edition); return; }
      rechecking.current = booksOnly && !!corrects;
      setJob(result); setWatch(true); setRetry(n=>n+1);
    } catch(e) { setNotice(errorText(e)); } finally { setWorking(false); }
  };
  const create = async () => {
    if (working || busy || !data) return;
    if (corrects) return request();
    setWorking(true); setNotice('');
    try {
      const result = await generate(scope,period,kind,prior,data.pin);
      open(result.id);
    } catch (e) { setNotice(errorText(e)); setWorking(false); }
  };
  return <div className="fr-generate">
    <div className="fr-chidi" aria-live="polite">
      <strong>Chidi · Finance</strong>
      <p>{fromRegister ? 'Choose issued invoices below. I’ll use their recorded payments and check the balance against the books.'
        : first ? suggestion ?? guidance[first.source] ?? first.title : 'I have the listed records for this period.'}</p>
      {job && <p>{job.message}</p>}
      {first && !fromRegister && !accountsFor(first) && <Button kind="secondary" disabled={working || !!file} onClick={()=>setSource(first)}>Check {first.title.toLowerCase()}</Button>}
      {monitor && !corrects && (!automatic || notice) && <Button kind="secondary" disabled={working || busy || !!file}
        onClick={()=>void request()}>Retry preparation</Button>}
    </div>
    <header>
      <div><span>Records for {period}</span><h3>{ready} of {data.inputs.length} sources ready</h3></div>
      <div className="fr-actions">
        {!!prior && <Button kind="secondary" disabled={working} onClick={()=>open(prior)}>View latest report</Button>}
        {(!automatic || (!corrects && missing.length>0 && ready>0)) &&
          <Button kind="start" disabled={working || busy || !!file || submitted || !data.inputs.some(s=>s.version)}
            onClick={()=>void create()}>{working && !file ? 'Preparing…' : corrects ? 'Prepare corrected draft' :
              automatic ? 'Preview incomplete draft' : 'Generate draft'}</Button>}
      </div>
    </header>
    <p>{kind==='accounts'||kind==='units' ? 'Company and unit reports share sales, costs and staff totals. ' : ''}
      Only supply missing or corrected records. The Finance Lead checks and approves the figures.</p>
    {corrects && <p className="fr-notice">Updating an approved report. Review the latest records and confirm any changes.
      The signed copy stays in report history. A corrected draft needs a new approval.</p>}
    {submitted && <p className="fr-notice">The current version is under review. Return it for changes before generating another draft.</p>}
    {message && <p role="status">{message}</p>}
    {data.books && <LedgerPanel key={data.books.pin ?? data.books.state}
      books={data.books} inputs={data.inputs} scope={scope} period={period} kind={kind}
      disabled={working || submitted || !!file} checking={busy}
      corrects={corrects} refresh={()=>request(true)} saved={refresh} />}
    {register && <InvoiceRegister key={scope+period} scope={scope} period={period}
      disabled={working || submitted || !!file} saved={refresh} />}
    <div className="fr-source-grid">{data.inputs.map(s=>
      <Button type="button" kind="bare" className="fr-source" key={s.source} aria-pressed={source?.source===s.source}
        disabled={working || !!file} onClick={()=>{setSource(s); setNotice(''); setAttested(false);}}>
        <strong>{s.title}</strong>
        <span>{s.version ? s.count+(s.count===1 ? ' record' : ' records')+' · Version '+s.version
          : s.source==='sales' && postedSales ? 'Review posted sales or add a file'
          : accountsFor(s) ? 'Review the books or add a file' :
            register && (s.source==='bills' || s.source==='settlements') ? 'Use the register or add a file' : 'File needed'}</span>
        {s.gaps.length ? <small>{s.gaps[0]}</small> : s.status==='received' && <small>Received</small>}
      </Button>)}</div>
    {source && <div className="fr-source-form">
      <h3>{source.title}</h3>
      {postedSales && source.source==='sales' &&
        <p>To match journal entries, use <strong>Sales by customer and unit</strong> in Connected books above.
          Only use this form for a separate, complete sales file. It replaces the breakdown for both reports.</p>}
      {register && source.source==='bills' && source.version>0 &&
        <p>A new file replaces this list. Add any issued invoices again after replacing it.</p>}
      <p>{source.help?.split(' Codes — ')[0]}</p>
      {source.help?.includes(' Codes — ') && <details><summary>File format and accepted labels</summary>
        <p>{source.help.split(' Codes — ')[1]}</p></details>}
      {source.gaps.slice(1).map(gap=><p key={gap}>{gap}</p>)}
      <a download={source.source+'-'+period+'.csv'} href={'data:text/csv;charset=utf-8,'+encodeURIComponent(source.columns.join(',')+'\r\n')}>Download column headings</a>
      <p>One sheet, one row per entry. Use YYYY-MM-DD dates, a unique reference and amounts in naira.
        For a month with no activity enter the date and <b>none</b> as the reference. Leave the other cells empty.
        Use an explicit zero for a bank balance or ledger control.</p>
      <FileUpload key={source.source} label="Source file" maxBytes={5242880} accept={['.csv','.xlsx']} pending={working}
        state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}}
        onFile={f=>{setFile(f);setAttested(false);}} onRemove={()=>{setFile(undefined);setAttested(false);}} />
      <Checkbox label="This file covers all entries for the listed periods, including any corrections." checked={attested}
        disabled={!file || working} onChange={e=>setAttested(e.target.checked)} />
      <Button kind="secondary" disabled={!attested || !file || working} onClick={()=>void update()}>
        {working ? 'Saving…' : source.version ? 'Save replacement' : 'Save records'}</Button>
    </div>}
    {notice && <p role="alert">{notice}</p>}
    {!!issues.length && <details open><summary>Checks needing attention ({issues.length})</summary>
      {issues.map(c=><p key={c.label}>{c.label} · {naira(c.difference)}. {c.action}</p>)}</details>}
  </div>;
}

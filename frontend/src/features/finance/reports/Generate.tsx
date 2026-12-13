'use client';

import { useCallback, useState } from 'react';
import { Button, Checkbox, FileUpload } from '@/components';
import { readiness, receive, generate, errorText, naira, useData, type Kind, type Source } from './service';

type Props = { scope:string; period:string; kind:Kind; prior:number; submitted:boolean; open:(id:number)=>void };

export function Generate(props:Props) {
  const [cycle,setCycle] = useState(0);
  const [message,setMessage] = useState('');
  return <InputList key={cycle} {...props} message={message} refresh={text=>{setMessage(text); setCycle(v=>v+1);}} />;
}

function InputList({ scope,period,kind,prior,submitted,open,message,refresh }:Props & {
  message:string; refresh:(message:string)=>void
}) {
  const load = useCallback(()=>readiness(scope,period,kind),[scope,period,kind]);
  const { data,error } = useData(load);
  const [working,setWorking] = useState(false);
  const [notice,setNotice] = useState('');
  const [source,setSource] = useState<Source>();
  const [file,setFile] = useState<File>();
  const [attested,setAttested] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Finding records for this period…</p>;
  const ready = data.inputs.filter(item=>item.status==='received').length;
  const issues = data.checks.filter(c=>!c.passed && !data.inputs.some(s=>s.gaps.includes(c.action)));
  const update = async () => {
    if (!file || !source || !attested || working) return;
    setWorking(true); setNotice('');
    try {
      const saved = await receive(scope,period,source,file);
      refresh(source.title+' saved as version '+saved.version+'.');
    } catch (e) { setNotice(errorText(e)); setWorking(false); }
  };
  const create = async () => {
    if (working || !data) return;
    setWorking(true); setNotice('');
    try {
      const result = await generate(scope,period,kind,prior,data.pin);
      open(result.id);
    } catch (e) { setNotice(errorText(e)); setWorking(false); }
  };
  return <div className="fr-generate">
    <header>
      <div><span>Records for {period}</span><h3>{ready} of {data.inputs.length} sources ready</h3></div>
      <div className="fr-actions">
        {!!prior && <Button kind="secondary" disabled={working} onClick={()=>open(prior)}>View latest report</Button>}
        <Button kind="start" disabled={working || !!file || submitted || !data.inputs.some(s=>s.version)}
          onClick={()=>void create()}>{working && !file ? 'Preparing…' : 'Generate draft'}</Button>
      </div>
    </header>
    <p>Import one complete file per source. Sales, costs and staff totals are shared between company and unit reports for this month.
      A draft can show gaps. Approval waits for all required records and checks.</p>
    {submitted && <p className="fr-notice">The current version is under review. Return it for changes before generating another draft.</p>}
    {message && <p role="status">{message}</p>}
    <div className="fr-source-grid">{data.inputs.map(s=>
      <Button type="button" kind="bare" className="fr-source" key={s.source} aria-pressed={source?.source===s.source}
        disabled={working || !!file} onClick={()=>{setSource(s); setNotice(''); setAttested(false);}}>
        <strong>{s.title}</strong>
        <span>{s.version ? s.count+(s.count===1 ? ' record' : ' records')+' · Version '+s.version : 'File needed'}</span>
        {s.gaps.length ? <small>{s.gaps[0]}</small> : <small>Received</small>}
      </Button>)}</div>
    {source && <div className="fr-source-form">
      <h3>{source.title}</h3>
      <p>{source.help}</p>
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

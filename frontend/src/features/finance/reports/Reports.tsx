'use client';

import { Button, Select, TextField, FileUpload } from '@/components';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useState } from 'react';

import { PrepareInvoiceButton } from '../PrepareInvoiceButton';

import { ActivityForm } from './ActivityForm';
import { ReportReader } from './ReportReader';
import { Generate } from './Generate';
import { coordinate, errorText, month, naira, nextMonthUpdate, options, today, upload, useData, type Kind, type Options } from './service';
import './reports.css';

export const names: Record<Kind, string> = {
  accounts: 'Management accounts', units: 'Business-unit financials',
  receivables: 'Receivables', forecast: 'Cash forecast',
};
const summaries = {
  accounts: 'Sales, expenses, profit and financial position.',
  units: 'Compare business units with company totals.',
  receivables: 'Check customer balances against the ledger.',
  forecast: 'Carry cash forward month by month.',
};

export function Reports() {
  const params = useSearchParams();
  return <ReportWorkspace key={params.toString()} />;
}

function ReportWorkspace() {
  const params = useSearchParams();
  const router = useRouter();
  const { data, error } = useData(options);
  const [scope, setScope] = useState(params.get('case') ?? '');
  const [period, setPeriod] = useState(params.get('period') || today().slice(0,7));
  const [edition, setEdition] = useState(Number(params.get('report')));
  const [refresh, setRefresh] = useState(0);
  const id = scope || data?.finance[0]?.id;
  function selectPeriod(nextScope: string, nextPeriod: string, nextEdition = 0) {
    setEdition(nextEdition); setScope(nextScope); setPeriod(nextPeriod);
    if (!nextPeriod || !nextScope) return;
    const query = new URLSearchParams({case:nextScope, period:nextPeriod});
    if (nextEdition) query.set('report',String(nextEdition));
    router.replace('/finance/reports?' + query, {scroll:false});
  }
  return <div className="fr">
    <header><div><span>Finance / Reporting</span><h1>Finance reports</h1></div>
      <div className="fr-fields">
        <Select label="Finance workspace" placeholder="Choose a workspace" value={id} onChange={s=>selectPeriod(s,period)}
          options={(data?.finance??[]).map(s=>({value:s.id,label:s.name+(s.sample ? ' (sample)' : '')}))} />
        <TextField label="Report month or forecast start" type="month" value={period} onChange={e => selectPeriod(id ?? '', e.target.value)} />
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Finding your reports…</p>}
    {data && !data.finance.length && <p>No Finance workspace is assigned to this account.</p>}
    {id && period && data && <Board key={[id,period,refresh].join('/')} scope={id} period={period} data={data} edition={edition}
      open={n=>{ if (n) selectPeriod(id,period,n); else setEdition(0); }}
      changeMonth={(p, n) => selectPeriod(id,p,n)} reload={() => setRefresh(v => v+1)} />}
  </div>;
}

type Props = { scope: string; period: string; data: Options; edition: number; open: (n: number) => void;
  changeMonth: (p: string, n: number) => void; reload: () => void };

function Board({ scope, period, data, edition, open, changeMonth, reload }: Props) {
  const load = useCallback(() => month(scope,period), [scope,period]);
  const { data: board, error } = useData(load, nextMonthUpdate);
  const params = useSearchParams();
  const requested = params.get('generate');
  const [kind, setKind] = useState<Kind | null>(!edition && requested && Object.hasOwn(names,requested) ? requested as Kind : null);
  const [monitor, setMonitor] = useState(params.get('prepare')==='1' && params.get('period')===period && params.get('case')===scope);
  const [notice, setNotice] = useState('');
  const [file,setFile] = useState<File>();
  const [saving, setSaving] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p role="status">Reading the selected month…</p>;
  const existing = board.reports.find(r => r.kind === kind);
  async function select(k:Kind,id?:number,follow=false) {
    if (saving) return;
    setSaving(true); setNotice(''); setFile(undefined);
    try {
      // Opening an active or failed check is read-only. It cannot spend
      // another provider call or silently restart a failed preparation.
      const saved = follow ? null : id ?? (await coordinate(scope,period,k)).edition;
      setMonitor(!saved);
      setKind(saved ? null : k);
      open(saved ?? 0);
    } catch (err) { setNotice(errorText(err)); } finally { setSaving(false); }
  }
  return <>
    {notice && <p role="alert">{notice}</p>}
    <div className="fr-grid">{(Object.keys(names) as Kind[]).map(k => {
      const item = board.reports.find(r => r.kind===k);
      const job = board.preparations?.find(p=>p.kind===k);
      const label = job && ({queued:'Queued',running:'Preparing',waiting:'Waiting for records',failed:'Needs attention'}[job.state]);
      return <Button kind="bare" key={k} className="fr-tile" aria-pressed={kind===k || (!!item && edition===item.id)}
        disabled={saving} onClick={() => void select(k,item?.id,!!job)}>
        <small aria-live="polite">{label ?? (item ? 'Version ' + item.version + ' / ' + item.state : 'From available records')}</small>
        <strong>{names[k]}</strong><span>{summaries[k]}</span><b>{job ? 'View progress' : item ? 'Open report' : 'Prepare report'} →</b>
      </Button>;
    })}</div>
    <div className="fr-actions">
      <PrepareInvoiceButton caseId={scope} />
      <Link href="/finance/payments">Review invoices and payments</Link>
      <Link href={'/finance/month-end?period='+period}>Month-end progress</Link>
      {!!board.recent.length && <Select label="Report history" placeholder="Choose a version" value={String(edition)} onChange={value=>{
        const r = board.recent.find(row => row.id===Number(value));
        setKind(null); if (r) changeMonth(r.period,r.id);
      }} options={board.recent.map(r=>({value:String(r.id),label:r.period+' · '+names[r.kind]+' · v'+r.version+' · '+r.state}))} />}
    </div>
    {kind && <section key={kind}>
      <h2>{names[kind]}</h2>
      <Generate scope={scope} period={period} kind={kind} prior={existing?.id ?? 0} submitted={existing?.state==='submitted'}
        monitor={monitor}
        open={id=>{setKind(null);open(id);reload();}} />
      <details className="fr-import"><summary>Check a completed workbook instead</summary>
      <p>Select the Excel workbook with supporting figures for {period}. We keep the original and check its saved figures.</p>
      <form className="fr-fields" onSubmit={async e => {
        e.preventDefault();
        if (!(file instanceof File)) return;
        setSaving(true); setNotice('');
        try {
          const next = await upload(scope,period,kind,existing?.id ?? 0,file);
          open(next.id); reload();
        } catch (err) { setNotice(errorText(err)); } finally { setSaving(false); }
      }}>
        <FileUpload label="Private workbook" accept={['.xlsx']} maxBytes={5242880} onFile={setFile} onRemove={()=>setFile(undefined)}
          state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}} pending={saving} />
        <Button type="submit" kind="start" disabled={saving || !file}>{saving ? 'Checking figures…' : 'Check workbook'}</Button>
      </form>
      </details>
    </section>}
    {!!edition && <ReportReader key={edition} scope={scope} edition={edition} reload={reload}
      replace={k => { open(0); setMonitor(false); setKind(k); }} />}
    {board.checks.length>0 && !edition && <section><h2>Company and unit checks</h2>{board.checks.map(c => <p key={c.label}>{c.label} · {c.passed ? 'Matches' : naira(c.difference)}</p>)}</section>}
    <ActivityForm data={data} board={board} scope={scope} period={period} reload={reload} />
  </>;
}

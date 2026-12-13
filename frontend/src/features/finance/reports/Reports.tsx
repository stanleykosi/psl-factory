'use client';

import { Button, Select, TextField, FileUpload } from '@/components';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useCallback, useState } from 'react';

import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';
import { useMe } from '@/shell/AppShell';

import { ActivityForm } from './ActivityForm';
import { ReportReader } from './ReportReader';
import { Generate } from './Generate';
import { errorText, month, naira, options, today, upload, useData, type Kind, type Options } from './service';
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
  const { data, error } = useData(options);
  const [scope, setScope] = useState(params.get('case') ?? '');
  const [period, setPeriod] = useState(params.get('period') || today().slice(0,7));
  const [edition, setEdition] = useState(Number(params.get('report')));
  const [refresh, setRefresh] = useState(0);
  const id = scope || data?.finance[0]?.id;
  return <div className="fr">
    <header><div><span>Finance / Reporting</span><h1>Finance reports</h1></div>
      <div className="fr-fields">
        <Select label="Finance workspace" placeholder="Choose a workspace" value={id} onChange={s=>{setEdition(0);setScope(s);}}
          options={(data?.finance??[]).map(s=>({value:s.id,label:s.name+(s.sample ? ' (sample)' : '')}))} />
        <TextField label="Report month or forecast start" type="month" value={period} onChange={e => { setEdition(0); setPeriod(e.target.value); }} />
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Finding your reports…</p>}
    {data && !data.finance.length && <p>No Finance workspace is assigned to this account.</p>}
    {id && period && data && <Board key={[id,period,refresh].join('/')} scope={id} period={period} data={data} edition={edition}
      open={setEdition} changeMonth={(p, n) => { setPeriod(p); setEdition(n); }} reload={() => setRefresh(v => v+1)} />}
  </div>;
}

type Props = { scope: string; period: string; data: Options; edition: number; open: (n: number) => void;
  changeMonth: (p: string, n: number) => void; reload: () => void };

function Board({ scope, period, data, edition, open, changeMonth, reload }: Props) {
  const me = useMe();
  const load = useCallback(() => month(scope,period), [scope,period]);
  const { data: board, error } = useData(load);
  const requested = useSearchParams().get('generate');
  const [kind, setKind] = useState<Kind | null>(!edition && requested && Object.hasOwn(names,requested) ? requested as Kind : null);
  const [invoice, setInvoice] = useState(false);
  const [notice, setNotice] = useState('');
  const [file,setFile] = useState<File>();
  const [saving, setSaving] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p role="status">Reading the selected month…</p>;
  const existing = board.reports.find(r => r.kind === kind);
  return <>
    <div className="fr-grid">{(Object.keys(names) as Kind[]).map(k => {
      const item = board.reports.find(r => r.kind===k);
      return <Button kind="bare" key={k} className="fr-tile" aria-pressed={item ? edition===item.id : kind===k}
        onClick={() => { setFile(undefined); setKind(item ? null : k); open(item?.id ?? 0); setNotice(''); }}>
        <small>{item ? 'Version ' + item.version + ' / ' + item.state : 'Start from records'}</small>
        <strong>{names[k]}</strong><span>{summaries[k]}</span><b>{item ? 'Open report' : 'Generate report'} →</b>
      </Button>;
    })}</div>
    <div className="fr-actions">
      {me.startable_lines.includes('pmo-finance/v1') && <Button kind="secondary" onClick={() => setInvoice(true)}>Prepare an invoice</Button>}
      <Link href="/finance/payments">Review invoices and payments</Link>
      <Link href={'/finance/month-end?period='+period}>Month-end checks</Link>
      <Link href="/assistant">Open Assistant</Link>
      {!!board.recent.length && <Select label="Report history" placeholder="Choose a version" value={String(edition)} onChange={value=>{
        const r = board.recent.find(row => row.id===Number(value));
        setKind(null); if (r) changeMonth(r.period,r.id);
      }} options={board.recent.map(r=>({value:String(r.id),label:r.period+' · '+names[r.kind]+' · v'+r.version+' · '+r.state}))} />}
    </div>
    {invoice && <StartWorkDrawer caseId={scope} prefill={{ line_key: 'pmo-finance/v1', intake: {} }} onClose={() => setInvoice(false)} />}
    {kind && <section key={kind}>
      <h2>{names[kind]}</h2>
      <Generate scope={scope} period={period} kind={kind} prior={existing?.id ?? 0} submitted={existing?.state==='submitted'}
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
      {notice && <p role="alert">{notice}</p>}
      </details>
    </section>}
    {!!edition && <ReportReader key={edition} scope={scope} edition={edition} reload={reload}
      replace={k => { open(0); setKind(k); }} />}
    {board.checks.length>0 && !edition && <section><h2>Company and unit checks</h2>{board.checks.map(c => <p key={c.label}>{c.label} · {c.passed ? 'Matches' : naira(c.difference)}</p>)}</section>}
    <ActivityForm data={data} board={board} scope={scope} period={period} reload={reload} />
  </>;
}

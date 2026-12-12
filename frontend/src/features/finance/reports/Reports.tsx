'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useCallback, useState } from 'react';

import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';
import { useMe } from '@/shell/AppShell';

import { ActivityForm } from './ActivityForm';
import { ReportReader } from './ReportReader';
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
  const { data, error } = useData(options);
  const [scope, setScope] = useState(params.get('case') ?? '');
  const [period, setPeriod] = useState(params.get('period') || today().slice(0,7));
  const [edition, setEdition] = useState(Number(params.get('report')));
  const [refresh, setRefresh] = useState(0);
  const id = scope || data?.finance[0]?.id;
  return <div className="fr">
    <header><div><span>Finance / Reporting</span><h1>Finance reports</h1></div>
      <div className="fr-fields">
        <label>Finance workspace<select value={id} onChange={e => { setEdition(0); setScope(e.target.value); }}>
          {data?.finance.map(s => <option key={s.id} value={s.id}>{s.name}{s.sample ? ' (sample)' : ''}</option>)}
        </select></label>
        <label>Report month or forecast start<input type="month" value={period} onChange={e => { setEdition(0); setPeriod(e.target.value); }} /></label>
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Finding your reports…</p>}
    {data && !data.finance.length && <p>No Finance workspace is assigned to this account.</p>}
    {id && period && data && <Board key={id+period+refresh} scope={id} period={period} data={data} edition={edition}
      open={setEdition} changeMonth={(p, n) => { setPeriod(p); setEdition(n); }} reload={() => setRefresh(v => v+1)} />}
  </div>;
}

type Props = { scope: string; period: string; data: Options; edition: number; open: (n: number) => void;
  changeMonth: (p: string, n: number) => void; reload: () => void };

function Board({ scope, period, data, edition, open, changeMonth, reload }: Props) {
  const me = useMe();
  const load = useCallback(() => month(scope,period), [scope,period]);
  const { data: board, error } = useData(load);
  const [kind, setKind] = useState<Kind | null>(null);
  const [invoice, setInvoice] = useState(false);
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p role="status">Reading the selected month…</p>;
  const existing = board.reports.find(r => r.kind === kind);
  return <>
    <div className="fr-grid">{(Object.keys(names) as Kind[]).map(k => {
      const item = board.reports.find(r => r.kind===k);
      return <button key={k} className="fr-tile" aria-pressed={item ? edition===item.id : kind===k}
        onClick={() => { setKind(item ? null : k); open(item?.id ?? 0); setNotice(''); }}>
        <small>{item ? 'Version ' + item.version + ' / ' + item.state : 'Choose workbook'}</small>
        <strong>{names[k]}</strong><span>{summaries[k]}</span><b>{item ? 'Open report' : 'Generate report'} →</b>
      </button>;
    })}</div>
    <div className="fr-actions">
      {me.startable_lines.includes('pmo-finance/v1') && <button onClick={() => setInvoice(true)}>Prepare an invoice</button>}
      <Link href="/finance/payments">Record or match payment</Link>
      <Link href={'/finance/month-end?period='+period}>Month-end checks</Link>
      <Link href="/assistant">Open Assistant</Link>
      {!!board.recent.length && <label>Report history<select value={edition} onChange={e => {
        const r = board.recent.find(row => row.id===Number(e.target.value));
        setKind(null); if (r) changeMonth(r.period,r.id); else open(0);
      }}><option value={0}>Choose a version</option>{board.recent.map(r => <option key={r.id} value={r.id}>{r.period} · {names[r.kind]} · v{r.version} · {r.state}</option>)}</select></label>}
    </div>
    {invoice && <StartWorkDrawer caseId={scope} prefill={{ line_key: 'pmo-finance/v1', intake: {} }} onClose={() => setInvoice(false)} />}
    {kind && <section key={kind}>
      <h2>{names[kind]}</h2>
      <p>Select the completed Excel workbook for {period}. We keep the original and check its saved figures. {kind==='forecast' ? 'Use the first month shown on the sheet.' : ''}</p>
      <form className="fr-fields" onSubmit={async e => {
        e.preventDefault();
        const file = new FormData(e.currentTarget).get('workbook');
        if (!(file instanceof File)) return;
        setSaving(true); setNotice('');
        try {
          const next = await upload(scope,period,kind,existing?.id ?? 0,file);
          open(next.id); reload();
        } catch (err) { setNotice(errorText(err)); } finally { setSaving(false); }
      }}>
        <label>Private workbook · up to 5 MB<input name="workbook" type="file" accept=".xlsx" required /></label>
        <button className="fr-primary" disabled={saving}>{saving ? 'Checking figures…' : existing ? 'Prepare new version' : 'Generate draft'}</button>
      </form>
      {notice && <p role="alert">{notice}</p>}
    </section>}
    {!!edition && <ReportReader key={edition} scope={scope} edition={edition} reload={reload}
      replace={k => { open(0); setKind(k); }} />}
    {board.checks.length>0 && !edition && <section><h2>Company and unit checks</h2>{board.checks.map(c => <p key={c.label}>{c.label} · {c.passed ? 'Matches' : naira(c.difference)}</p>)}</section>}
    <ActivityForm data={data} board={board} scope={scope} period={period} reload={reload} />
  </>;
}

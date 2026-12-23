'use client';

import { Breadcrumb, Button, buttonClass, Callout, Disclosure, FileUpload, Loading, MonthField, PageTitle, SampleLabel, Select, Tag } from '@/components';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useState, type ReactNode } from 'react';

import { useMe } from '@/shell/AppShell';
import { UUID } from '@/shell/staffHref';

import { PrepareInvoiceButton } from '../PrepareInvoiceButton';

import { ActivityForm } from './ActivityForm';
import { ReportReader } from './ReportReader';
import { Generate } from './Generate';
import { MonthHub } from './MonthHub';
import { useChanges } from './seen';
import { coordinate, errorText, month, naira, nextMonthUpdate, options, today, upload, useData, type Kind, type Options } from './service';
import './reports.css';

export const names: Record<Kind, string> = {
  accounts: 'Management accounts', units: 'Business-unit financials',
  receivables: 'Receivables', forecast: 'Cash forecast',
};

const PERIOD = /^\d{4}-(0[1-9]|1[0-2])$/;
const monthName = (period: string) =>
  PERIOD.test(period) ? new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(period + '-01')) : period;

function InvalidLink() {
  return <Callout kind="problem">This report link is invalid. <Link href="/finance/reports">Open monthly reports</Link></Callout>;
}

export function Reports() {
  const params = useSearchParams();
  const period = params.get('period');
  const report = params.get('report');
  const scope = params.get('case');
  if ((period !== null && !PERIOD.test(period)) ||
      (report !== null && (!/^[1-9]\d*$/.test(report) || !Number.isSafeInteger(Number(report)))) ||
      (scope !== null && !UUID.test(scope))) return <InvalidLink />;
  return <ReportWorkspace key={params.toString()} />;
}

function ReportWorkspace() {
  const params = useSearchParams();
  const router = useRouter();
  const me = useMe();
  const { data, error } = useData(options);
  const urlScope = params.get('case') ?? '';
  const [scope, setScope] = useState(urlScope);
  const [period, setPeriod] = useState(params.get('period') || today().slice(0,7));
  const [edition, setEdition] = useState(Number(params.get('report')));
  const [refresh, setRefresh] = useState(0);
  // Only mount a board for a workspace in this viewer's current list.
  const workspaces = data?.finance ?? [];
  const id = data ? scope || workspaces[0]?.id || '' : '';
  if (id && (!UUID.test(id) || !workspaces.some(s => s.id === id))) return <InvalidLink />;
  function selectPeriod(nextScope: string, nextPeriod: string, nextEdition = 0) {
    setEdition(nextEdition); setScope(nextScope); setPeriod(nextPeriod);
    if (!nextPeriod || !nextScope) return;
    const query = new URLSearchParams({case:nextScope, period:nextPeriod});
    if (nextEdition) query.set('report',String(nextEdition));
    router.replace('/finance/reports?' + query, {scroll:false});
  }
  const head = (chips: ReactNode) => <header className="fr-head">
    <div className="fr-head__main">
      <PageTitle above={<Breadcrumb items={[{ label: 'Finance', href: '/my-work' }]} current={`Monthly reports · ${monthName(period)}`} />} size={34} phoneSize={26}>Monthly Finance reports</PageTitle>
      {id && <p>{workspaces.find(s => s.id === id)?.name ?? ''} · {monthName(period)}</p>}
    </div>
    <div className="fr-head__side">
      {chips}
      {workspaces.length > 1 && <Select label="Finance workspace" placeholder="Choose a workspace" value={id} onChange={s => selectPeriod(s, period)}
        options={workspaces.map(s => ({ value: s.id, label: s.name + (s.sample ? ' (sample)' : '') }))} />}
      <MonthField label="Report month or forecast start" hideLabel value={period} onChange={m => selectPeriod(id ?? '', m)} />
    </div>
  </header>;
  return <div className="fr">
    {!id && !data && head(null)}
    {error && <Callout kind="problem" announce={false}>{error}</Callout>}
    {!id && !data && !error && <Loading>Finding your reports…</Loading>}
    {data && !data.finance.length && <>{head(null)}<Callout kind="info">No Finance workspace is assigned to this account.</Callout></>}
    {id && PERIOD.test(period) && <Board key={JSON.stringify([me.viewer_scope,id,period,refresh])} head={head} scope={id} period={period} data={data} edition={edition}
      open={n=>{ if (n) selectPeriod(id,period,n); else setEdition(0); }}
      changeMonth={(p, n) => selectPeriod(id,p,n)} reload={() => setRefresh(v => v+1)} />}
  </div>;
}

type Props = { head: (chips: ReactNode) => ReactNode; scope: string; period: string; data: Options | undefined; edition: number; open: (n: number) => void;
  changeMonth: (p: string, n: number) => void; reload: () => void };

function Board({ head, scope, period, data, edition, open, changeMonth, reload }: Props) {
  const load = useCallback(() => month(scope,period), [scope,period]);
  const { data: board, error } = useData(load, nextMonthUpdate);
  const params = useSearchParams();
  const requested = params.get('generate');
  const [kind, setKind] = useState<Kind | null>(!edition && requested && Object.hasOwn(names,requested) ? requested as Kind : null);
  const [monitor, setMonitor] = useState(params.get('prepare')==='1' && params.get('period')===period && params.get('case')===scope);
  const [notice, setNotice] = useState('');
  const [file,setFile] = useState<File>();
  const [saving, setSaving] = useState(false);
  const me = useMe();
  const changes = useChanges(me.viewer_scope, scope, period, board?.hub);
  const openGenerated = useCallback((id: number) => {
    setKind(null);
    open(id);
    reload();
  }, [open, reload]);
  if (error) return <>{head(null)}<Callout kind="problem" announce={false}>{error}</Callout></>;
  if (!board) return <>{head(null)}<Loading>Reading the selected month…</Loading></>;
  const existing = board.reports.find(r => r.kind === kind);
  const evidence = params.get('activity') === '1';
  const admin = me.positions.some(p => p.role === 'admin');
  const toReview = board.activity.some(a => a.can_review);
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
  const updated = changes.length ? board.hub.changes[0]?.at : undefined;
  const headline = board.hub.headline;
  const chips = <div className="fr-chips">
    {data?.finance.find(s => s.id === scope)?.sample && <SampleLabel />}
    {updated ? <Tag tone="done">{'UPDATED ' + new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(updated)).replace(',', '').toUpperCase()}</Tag>
      : headline && <Tag tone={headline.tone === 'danger' ? 'person' : 'waiting'}>{headline.label.toUpperCase()}</Tag>}
  </div>;
  return <>
    {head(chips)}
    {notice && <Callout kind="problem">{notice}</Callout>}
    <MonthHub scope={scope} period={period} hub={board.hub} monthName={monthName(period)} reload={reload} changes={changes} you={me.name}
      onReport={(k, id) => { if (k in names) void select(k as Kind, id || undefined, !!board.preparations?.some(p => p.kind === k)); }}
      onBooks={() => { setKind('accounts'); open(0); }} />
    <div className="fr-actions">
      <PrepareInvoiceButton caseId={scope} />
      <Link href="/finance/payments" className={buttonClass('secondary')}>Review invoices and payments</Link>
      <Link href={'/finance/month-end?period='+period} className={buttonClass('secondary')}>Month-end progress</Link>
      {!!board.recent.length && <Select label="Report history" placeholder="Choose a version" value={String(edition)} onChange={value=>{
        const r = board.recent.find(row => row.id===Number(value));
        setKind(null); if (r) changeMonth(r.period,r.id);
      }} options={board.recent.map(r=>({value:String(r.id),label:r.period+' · '+names[r.kind]+' · version '+r.version+' · '+r.state+(r.provisional ? ', provisional' : '')}))} />}
    </div>
    {kind && <section key={kind} className="fr-section">
      <h2 className="fr-title">{names[kind]}</h2>
      <Generate scope={scope} period={period} kind={kind} prior={existing?.id ?? 0} submitted={existing?.state==='submitted'}
        monitor={monitor}
        open={openGenerated} />
      <Disclosure summary="Check a completed workbook instead">
      <form className="fr-stack" onSubmit={async e => {
        e.preventDefault();
        if (!(file instanceof File)) return;
        setSaving(true); setNotice('');
        try {
          const next = await upload(scope,period,kind,existing?.id ?? 0,file);
          open(next.id); reload();
        } catch (err) { setNotice(errorText(err)); } finally { setSaving(false); }
      }}>
        <p>Select the Excel workbook with supporting figures for {period}. We keep the original and check its saved figures.</p>
        <FileUpload label="Private workbook" accept={['.xlsx']} maxBytes={5242880} onFile={setFile} onRemove={()=>setFile(undefined)}
          state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}} pending={saving} />
        <Button type="submit" disabled={saving || !file}>{saving ? 'Checking figures…' : 'Check workbook'}</Button>
      </form>
      </Disclosure>
    </section>}
    {!!edition && <ReportReader key={edition} scope={scope} period={period} edition={edition} reload={reload}
      replace={k => { open(0); setMonitor(false); setKind(k); }} />}
    {board.checks.length>0 && !edition && <section className="fr-section"><h2 className="fr-title">Company and unit checks</h2>{board.checks.map(c => <p key={c.label}>{c.label} · {c.passed ? 'Matches' : naira(c.difference)}</p>)}</section>}
    {evidence && data ? <ActivityForm data={data} board={board} scope={scope} period={period} reload={reload} />
      : (admin || toReview) && <Link href={'/finance/reports?'+new URLSearchParams({case:scope,period,activity:'1'})} className="psl-link">Open service evidence</Link>}
  </>;
}

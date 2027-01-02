import { Button, buttonClass, Callout, Disclosure, Loading, Panel, Select, StationTrack, Table, Tag, TextField, type TagTone } from '@/components';
import { useCallback, useState } from 'react';

import { NotIn } from './NotIn';
import { monthName, names } from './words';
import { ask, errorText, naira, report, review, useData, type Kind, type Report } from './service';

type Props = { scope: string; period: string; edition: number; reload: () => void; replace: (k: Kind) => void };
const historyWord: Record<string, string> = { submitted: 'Sent for review', approved: 'Approved', returned: 'Returned for changes', support: 'Added a supporting reference' };
const labels = { submitted: 'Send for review', approved: 'Approve this version', returned: 'Return for changes', support: 'Add supporting reference' };

export function BookComparison({ row }: { row: Pick<Report,'kind'|'sheets'|'figures'> }) {
  if (row.kind!=='receivables' || !row.sheets.includes('Book comparison')) return null;
  // The uploaded historical template has its own GL closing figure. Only a
  // generated statement can carry the server's comparison in the SUMMARY trace.
  const message = row.figures.find(f=>f.key==='ledger' && f.basis==='generated' && f.source.startsWith('SUMMARY!'))?.trace[0];
  if (!message) return null;
  return <Callout kind="info" plain announce={false}><p><strong>Invoice and payment checks</strong> {message}</p></Callout>;
}

/** A figure with no amount says which of the two it is; it is never shown as nothing. */
const amountWords = (f: { amount: string | null; gap: string }) => f.amount !== null || !/^(Not in yet|Can’t be worked out)/.test(f.gap)
  ? naira(f.amount) : f.gap.startsWith('Not') ? 'Not in yet' : 'Can’t be worked out yet';

export function ReportReader({ scope, period, edition, reload, replace }: Props) {
  const load = useCallback(() => report(scope,edition), [scope,edition]);
  const { data: row, error } = useData(load);
  const [answer, setAnswer] = useState('');
  const [selected, setSelected] = useState('');
  const [filter,setFilter] = useState('');
  const [note,setNote] = useState('');
  const [notice,setNotice] = useState('');
  const [busy,setBusy] = useState(false);
  if (error) return <Callout kind="problem" announce={false}>{error}</Callout>;
  if (!row) return <Loading>Reading source figures…</Loading>;
  if (row.period !== period || row.id !== edition) return <Callout kind="problem">This version does not match the selected month or report. Choose a version from Report history.</Callout>;
  const current = row.figures.find(f => f.key===selected);
  const lines = row.figures.filter(f => !filter || (filter==='gaps' ? f.gap && !f.support : f.section===filter));
  const act = async (action: keyof typeof labels) => {
    setBusy(true); setNotice('');
    try {
      await review(scope, edition, { action, note, pin: row.pin, ...(action==='support' ? { key: selected } : {}) });
      reload();
    } catch (e) { setNotice(errorText(e)); } finally { setBusy(false); }
  };
  const explain = async (question: string, key?: string) => {
    setBusy(true); setAnswer('');
    try { setAnswer((await ask(scope,edition,question,key)).answer); }
    catch (e) { setAnswer(errorText(e)); } finally { setBusy(false); }
  };
  const fails = row.checks.filter(c=>!c.passed);
  const stateTone: Record<string, TagTone> = { approved: 'done', submitted: 'waiting', returned: 'person', draft: 'neutral' };
  const stateWord: Record<string, string> = { approved: 'Approved', submitted: 'With the Finance Lead', returned: 'Returned for changes', draft: 'Draft' };
  const step = row.state==='approved' ? 2 : row.state==='submitted' ? 1 : 0;
  const track = [['Draft','Check the figures'],['Finance Lead review','Approve or return'],['Approved workbook','Download the copy']]
    .map(([name,text],i) => ({ name, text, status: (i<step ? 'done' : i===step ? (row.state==='approved' ? 'verified' : row.state==='submitted' ? 'waiting' : 'person') : 'todo') as 'done'|'verified'|'waiting'|'person'|'todo' }));
  return <section className="fr-section">
    <header className="fr-head"><div className="fr-head__main"><h2 className="fr-title">{names[row.kind]}, {monthName(row.period)}</h2>
      {/* a workbook Chidi made is named for the month; only an uploaded file's own name says anything more */}
      <p>Version {row.version}{row.name.endsWith(` ${row.period}.xlsx`) ? '' : ` · ${row.name}`}</p>
      <Tag tone={row.provisional ? 'waiting' : stateTone[row.state] ?? 'neutral'}>{row.provisional ? 'Provisional' : stateWord[row.state] ?? row.state}</Tag></div>
      <div className="fr-actions">
        <a className={buttonClass('secondary')} download href={'/api/v1/finance/reports/'+scope+'/edition/'+edition+'/file'}>Download Finance copy</a>
        {row.current && row.state!=='submitted' && <Button kind="secondary" onClick={() => replace(row.kind)}>Update records or workbook</Button>}
      </div>
    </header>
    {!!row.not_in?.length && <NotIn items={row.not_in} />}
    {!!row.month_notes?.length && <Callout kind="info" plain announce={false}>{row.month_notes.map(n => <p key={n}>{n}</p>)}</Callout>}
    {!!row.no_postings?.length && <Disclosure summary={`${row.no_postings.length} account${row.no_postings.length === 1 ? '' : 's'} had months with no postings in the books`}>
      <p>Those months count as ₦0.</p>
      <ul>{row.no_postings.map(a => <li key={a.account}>{a.account} · {a.months}</li>)}</ul>
    </Disclosure>}
    <StationTrack stations={track} label="Finance review progress" />
    {!(row.state === 'draft' && !row.allowed.length) && <p>{row.provisional ? 'Approved as provisional, with the items under “What’s not in yet”. Download the reviewed workbook above. When one of them arrives, make an updated version and approve that.'
      : row.state==='approved' ? 'Approved. Download the reviewed workbook above.' : row.state==='submitted'
      ? 'The Finance Lead can approve this version once all checks pass or return it for corrections.'
      : row.state==='returned' ? 'Returned for changes. Check the review note below before correcting the records.'
      : 'Check the figures and send this version for Finance Lead review.'}</p>}
    <p>Private copy · {row.sheets.length} source sheets with saved values and a review tab. Check access before sharing.</p>
    {(!row.current || row.stale) && (row.state==='approved'
      ? <Callout kind="info" announce={false}>{row.current ? 'This report stays as approved. There are newer figures or records, and a new version can be prepared.' : 'This report stays as approved. A newer version of it has been prepared.'}</Callout>
      : <Callout kind="warning">{(row.current && row.behind) || 'There is a newer version or newer records. Check the current report before relying on these figures.'}
        {row.current && row.behind?.includes('under Ledger checks') && <> <a className="psl-link" href="#mh-inputs">Go to Ledger checks</a></>}</Callout>)}
    <Table caption="Report totals" rows={[
        ['Report figures', String(row.figures.length)],
        [row.kind==='receivables' && row.sheets.includes('Book comparison') ? 'Balance checks passed' : 'Checks passed', `${row.checks.length-fails.length} / ${row.checks.length}`],
        [row.not_in?.length ? 'Figures not in yet or needing records' : 'Records needed', String(row.pending)],
        ...(row.activity!==null ? [['Accepted service fees', naira(row.activity)]] : []),
      ]} rowKey={r=>r[0]} empty="No totals."
      columns={[{key:'name',header:'Measure',cell:r=>r[0]},{key:'value',header:'Value',num:true,cell:r=>r[1]}]} />
    <BookComparison row={row} />
    {row.preparation_steps && <Disclosure summary="How Chidi prepared this version">
      <p>PSL Factory calculated the figures from the saved records, in the order below.</p>
      <ol>{row.preparation_steps.map(step => <li key={step.step}>
        <strong>{step.step === 'evidence' ? 'Check for missing records' : 'Check the calculations'}</strong>
        <p>{step.records.length ? step.records.join(' · ') : step.step === 'evidence'
          ? 'No records were missing at preparation.' : 'No amounts were available to calculate.'}</p>
      </li>)}</ol>
    </Disclosure>}
    <Disclosure summary={fails.length ? 'Checks needing attention' : 'Show checks'} defaultOpen={fails.length>0}>
      <Table caption="Checks" rows={row.checks} rowKey={c=>c.label} empty="No checks for this report."
        columns={[
          {key:'check',header:'Check',cell:c=><b>{c.label}</b>},
          {key:'result',header:'Result',cell:c=><Tag tone={c.passed ? 'done' : c.difference===null ? 'neutral' : 'person'}>{c.passed ? 'Matches' : c.difference===null ? 'Not checked' : 'Differs'}</Tag>},
          {key:'diff',header:'Difference',num:true,cell:c=>c.passed || c.difference===null ? '' : naira(c.difference)},
          {key:'action',header:'What to do',cell:c=>c.passed ? '' : c.action},
        ]} />
    </Disclosure>
    <div className="fr-reader">
      <div className="fr-stack">
        <Select label="Figures in naira" placeholder="All sections" value={filter || 'all'} onChange={s=>{ setFilter(s==='all'?'':s);setSelected('');setAnswer(''); }}
          options={[{value:'all',label:'All sections'},{value:'gaps',label:'Missing records'},...[...new Set(row.figures.map(f=>f.section))].map(s=>({value:s,label:s}))]} />
        <Table caption="Figures in naira" rows={lines} rowKey={f=>f.key} empty="No outstanding figures in this selection."
          rowState={f=>selected===f.key ? 'current' : undefined}
          columns={[
            {key:'figure',header:'Figure',cell:f=><>{f.label}{f.gap && !f.support && <><br />{f.amount===null ? <small>{f.gap}</small> : <Tag tone="person">Check the records</Tag>}</>}
              {f.note && <><br /><small>{f.note}</small></>}</>},
            {key:'section',header:'Section',cell:f=>f.section},
            {key:'amount',header:'Amount',num:true,cell:f=>amountWords(f)},
            {key:'pick',header:'Show source',hideHeader:true,cell:f=><Button kind="secondary" size="sm" disabled={busy} aria-pressed={selected===f.key}
              onClick={() => { setSelected(f.key===selected ? '' : f.key); setAnswer(''); setNote(''); }}>{selected===f.key ? 'Hide source' : 'Show source'}</Button>},
          ]} />
      </div>
      <Panel as="aside" head="Source and questions" headingLevel={3} darkHead>
        <div className="fr-stack">
        {current ? <>
          <h4 className="fr-sub">{current.label} · {amountWords(current)}</h4>
          {current.gap && <Callout kind="warning">{current.gap}</Callout>}
          {current.note && <p>{current.note}</p>}
          {current.support && <p>Supporting reference · {current.support}</p>}
          <Disclosure summary="How this was worked out" defaultOpen>{current.trace.map((t,i) => <p key={i}>{t}</p>)}</Disclosure>
          <Button kind="secondary" onClick={() => { setSelected(''); setAnswer(''); }}>Ask about the full report</Button>
        </> : <p>Select a figure to see its source and calculation.</p>}
        <h4 className="fr-sub">Ask Chidi</h4>
        <div className="fr-actions">
          <Button kind="secondary" disabled={busy} onClick={() => void explain('Report summary',selected || undefined)}>{current ? 'Explain this figure' : 'Summarise report'}</Button>
          <Button kind="secondary" disabled={busy} onClick={() => void explain('What is missing?')}>What is missing?</Button>
        </div>
        <form className="fr-stack" onSubmit={e => {
          e.preventDefault(); void explain(String(new FormData(e.currentTarget).get('question')),selected || undefined);
        }}>
          <TextField label="Question" name="question" maxLength={800} required placeholder="Where did profit come from?" />
          <Button type="submit" kind="secondary" disabled={busy}>Ask</Button>
        </form>
        {answer && <p role="status" className="fr-answer">{answer}</p>}
        </div>
      </Panel>
    </div>
    <h3 className="fr-sub">Finance review</h3>
    {row.hold && row.state==='submitted' ? <Callout kind="warning" announce={false}>{row.hold}</Callout>
      : row.approve_as==='provisional' && row.allowed.includes('approved') ? <Callout kind="warning" announce={false}>Some things are not in yet. Approving signs this version as provisional, with the list under “What’s not in yet”.</Callout>
      : !!row.pending || !!fails.length ? <p>Resolve the differences and missing inputs before approval. A reviewer can return this draft with a note.</p> : <p>Check the supporting records before signing off.</p>}
    {!!row.allowed.length && <div className="fr-stack">
      <TextField label="Review note or source reference" value={note} onChange={e => setNote(e.target.value)} maxLength={800} />
      <div className="fr-actions">{row.allowed.map(a => a==='support' && (!current?.gap || current.amount===null) ? null :
        <Button key={a} kind={a==='submitted' || a==='approved' ? 'primary' : 'secondary'} disabled={busy || !note.trim()}
          onClick={() => void act(a as keyof typeof labels)}>{a==='approved' && row.approve_as==='provisional' ? 'Approve as provisional' : labels[a as keyof typeof labels]}</Button>)}</div>
    </div>}
    {notice && <Callout kind="problem">{notice}</Callout>}
    {!!row.history.length && <Table caption="Review history" rows={row.history} rowKey={h=>h.at+h.action} empty="No review history."
      columns={[
        {key:'action',header:'Action',cell:h=>h.action==='approved' && row.provisional ? 'Approved as provisional' : historyWord[h.action] ?? h.action},
        {key:'at',header:'When',cell:h=>new Date(h.at).toLocaleString('en-GB')},
        {key:'note',header:'Note',cell:h=>h.note},
      ]} />}
  </section>;
}

import { Button, Select, TextField } from '@/components';
import { useCallback, useState } from 'react';

import { ask, errorText, naira, report, review, useData, type Kind, type Report } from './service';

type Props = { scope: string; edition: number; reload: () => void; replace: (k: Kind) => void };
const labels = { submitted: 'Send for review', approved: 'Approve this version', returned: 'Return for changes', support: 'Add supporting reference' };

export function BookComparison({ row }: { row: Pick<Report,'kind'|'sheets'|'figures'> }) {
  if (row.kind!=='receivables' || !row.sheets.includes('Book comparison')) return null;
  // The uploaded historical template has its own GL closing figure. Only a
  // generated statement can carry the server's comparison in the SUMMARY trace.
  const message = row.figures.find(f=>f.key==='ledger' && f.basis==='generated' && f.source.startsWith('SUMMARY!'))?.trace[0];
  if (!message) return null;
  return <section className="fr-chidi" aria-label="Invoice and payment comparison">
    <strong>Invoice and payment checks</strong>
    <p>{message}</p>
  </section>;
}

export function ReportReader({ scope, edition, reload, replace }: Props) {
  const load = useCallback(() => report(scope,edition), [scope,edition]);
  const { data: row, error } = useData(load);
  const [answer, setAnswer] = useState('');
  const [selected, setSelected] = useState('');
  const [filter,setFilter] = useState('');
  const [note,setNote] = useState('');
  const [notice,setNotice] = useState('');
  const [busy,setBusy] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!row) return <p role="status">Reading source figures…</p>;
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
  return <section>
    <header><div><span>{row.period} / Version {row.version} / {row.state}</span><h2>{row.name}</h2></div>
      <div className="fr-actions">
        <a download href={'/api/v1/finance/reports/'+scope+'/edition/'+edition+'/file'}>Download Finance copy</a>
        {row.current && row.state!=='submitted' && <Button kind="secondary" onClick={() => replace(row.kind)}>Update records or workbook</Button>}
      </div>
    </header>
    <ol className="fr-steps" aria-label="Finance review progress">
      {['Draft','Finance Lead review','Approved workbook'].map((label,i)=><li key={label}
        aria-current={i===(row.state==='approved'?2:row.state==='submitted'?1:0)?'step':undefined}>{i+1}. {label}</li>)}
    </ol>
    <p>{row.state==='approved' ? 'Approved. Download the reviewed workbook above.' : row.state==='submitted'
      ? 'The Finance Lead can approve this version once all checks pass or return it for corrections.'
      : row.state==='returned' ? 'Returned for changes. Check the review note below before correcting the records.'
      : 'Check the figures and send this version for Finance Lead review.'}</p>
    <p>Private copy · {row.sheets.length} source sheets with saved values and a review tab. Check access before sharing.</p>
    {(!row.current || row.stale) && <p role="alert">There is a newer version or newer evidence. Check the current report before relying on these figures.</p>}
    <div className="fr-grid">
      <div className="fr-metric"><span>Report figures</span><strong>{row.figures.length}</strong></div>
      <div className="fr-metric"><span>{row.kind==='receivables' && row.sheets.includes('Book comparison') ? 'Balance checks passed' : 'Checks passed'}</span><strong>{row.checks.length-fails.length} / {row.checks.length}</strong></div>
      <div className="fr-metric"><span>Evidence needed</span><strong>{row.pending}</strong></div>
      {row.activity!==null && <div className="fr-metric"><span>Accepted service fees</span><strong>{naira(row.activity)}</strong></div>}
    </div>
    <BookComparison row={row} />
    {row.preparation_steps && <details>
      <summary>How Chidi prepared this version</summary>
      <p>The coordinator chose the order below. PSL Factory calculated the figures from the saved records.</p>
      <ol>{row.preparation_steps.map(step => <li key={step.step}>
        <strong>{step.step === 'evidence' ? 'Check for missing records' : 'Check the calculations'}</strong>
        <p>{step.records.length ? step.records.join(' · ') : step.step === 'evidence'
          ? 'No records were missing at preparation.' : 'No amounts were available to calculate.'}</p>
      </li>)}</ol>
    </details>}
    <details open={fails.length>0}><summary>{fails.length ? 'Checks needing attention' : 'Show checks'}</summary>
      {row.checks.map((c,i) => <p key={i}><b>{c.label}</b> · {c.passed ? 'Matches' : naira(c.difference)+' — '+c.action}</p>)}
    </details>
    <div className="fr-reader">
      <div>
        <Select label="Figures in naira" placeholder="All sections" value={filter || 'all'} onChange={s=>{ setFilter(s==='all'?'':s);setSelected('');setAnswer(''); }}
          options={[{value:'all',label:'All sections'},{value:'gaps',label:'Missing evidence'},...[...new Set(row.figures.map(f=>f.section))].map(s=>({value:s,label:s}))]} />
        <div className="fr-lines">{lines.map(f => <Button kind="bare" key={f.key} disabled={busy} aria-pressed={selected===f.key}
          onClick={() => { setSelected(f.key===selected ? '' : f.key); setAnswer(''); setNote(''); }}>
          <span>{f.label}<small>{f.section} · {f.basis}{f.gap && !f.support ? ' · Check evidence' : ''}</small></span>
          <b>{naira(f.amount)}</b>
        </Button>)}
        {!lines.length && <p>No outstanding figures in this selection.</p>}</div>
      </div>
      <aside>
        {current ? <>
          <small>{current.source} / {current.basis}</small><h3>{current.label} · {naira(current.amount)}</h3>
          {current.gap && <p className="fr-notice">{current.gap}</p>}
          {current.support && <p>Supporting reference · {current.support}</p>}
          <details open><summary>How this was worked out</summary>{current.trace.map((t,i) => <p key={i}>{t}</p>)}</details>
          <Button kind="secondary" onClick={() => { setSelected(''); setAnswer(''); }}>Ask about the full report</Button>
        </> : <p>Select a figure to see its source and calculation.</p>}
        <h3>Ask Chidi</h3>
        <div className="fr-actions">
          <Button kind="secondary" disabled={busy} onClick={() => void explain('Report summary',selected || undefined)}>{current ? 'Explain this figure' : 'Summarise report'}</Button>
          <Button kind="secondary" disabled={busy} onClick={() => void explain('What is missing?')}>What is missing?</Button>
        </div>
        <form className="fr-fields" onSubmit={e => {
          e.preventDefault(); void explain(String(new FormData(e.currentTarget).get('question')),selected || undefined);
        }}>
          <TextField label="Question" name="question" maxLength={800} required placeholder="Where did profit come from?" />
          <Button type="submit" disabled={busy}>Ask</Button>
        </form>
        {answer && <p role="status" className="fr-answer">{answer}</p>}
      </aside>
    </div>
    <h3>Finance review</h3>
    {!!row.pending || !!fails.length ? <p>Resolve the differences and missing inputs before approval. A reviewer can return this draft with a note.</p> : <p>Check the supporting records before signing off.</p>}
    {!!row.allowed.length && <>
      <TextField label="Review note or source reference" value={note} onChange={e => setNote(e.target.value)} maxLength={800} />
      <div className="fr-actions">{row.allowed.map(a => a==='support' && (!current?.gap || current.amount===null) ? null :
        <Button key={a} kind={a==='submitted' || a==='approved' ? 'start' : 'secondary'} disabled={busy || !note.trim()}
          onClick={() => void act(a as keyof typeof labels)}>{labels[a as keyof typeof labels]}</Button>)}</div>
    </>}
    {notice && <p role="alert">{notice}</p>}
    {row.history.map((h,i) => <p key={i}><strong>{h.action}</strong> · {new Date(h.at).toLocaleString('en-GB')} · {h.note}</p>)}
  </section>;
}

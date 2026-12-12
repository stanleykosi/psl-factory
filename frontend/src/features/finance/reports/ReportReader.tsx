import { useCallback, useState } from 'react';

import { ask, errorText, naira, report, review, useData, type Kind } from './service';

type Props = { scope: string; edition: number; reload: () => void; replace: (k: Kind) => void };
const labels = { submitted: 'Send for review', approved: 'Approve this version', returned: 'Return for changes', support: 'Add supporting reference' };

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
        {row.current && row.state!=='submitted' && <button onClick={() => replace(row.kind)}>Upload a revision</button>}
      </div>
    </header>
    <p>Private copy · {row.sheets.length} source sheets with saved values and a review tab. Check access before sharing.</p>
    {(!row.current || row.stale) && <p role="alert">There is a newer version or newer evidence. Check the current report before relying on these figures.</p>}
    <div className="fr-grid">
      <div className="fr-metric"><span>Report figures</span><strong>{row.figures.length}</strong></div>
      <div className="fr-metric"><span>Checks passed</span><strong>{row.checks.length-fails.length} / {row.checks.length}</strong></div>
      <div className="fr-metric"><span>Evidence needed</span><strong>{row.pending}</strong></div>
      {row.activity!==null && <div className="fr-metric"><span>Accepted service fees</span><strong>{naira(row.activity)}</strong></div>}
    </div>
    <details open={fails.length>0}><summary>{fails.length ? 'Checks needing attention' : 'Show checks'}</summary>
      {row.checks.map((c,i) => <p key={i}><b>{c.label}</b> · {c.passed ? 'Matches' : naira(c.difference)+' — '+c.action}</p>)}
    </details>
    <div className="fr-reader">
      <div>
        <label>Figures in naira<select value={filter} onChange={e => { setFilter(e.target.value); setSelected(''); setAnswer(''); }}>
          <option value="">All sections</option><option value="gaps">Missing evidence</option>
          {[...new Set(row.figures.map(f=>f.section))].map(s => <option key={s}>{s}</option>)}
        </select></label>
        <div className="fr-lines">{lines.map(f => <button key={f.key} disabled={busy} aria-pressed={selected===f.key}
          onClick={() => { setSelected(f.key===selected ? '' : f.key); setAnswer(''); setNote(''); }}>
          <span>{f.label}<small>{f.section} · {f.basis}{f.gap && !f.support ? ' · Check evidence' : ''}</small></span>
          <b>{naira(f.amount)}</b>
        </button>)}
        {!lines.length && <p>No outstanding figures in this selection.</p>}</div>
      </div>
      <aside>
        {current ? <>
          <small>{current.source} / {current.basis}</small><h3>{current.label} · {naira(current.amount)}</h3>
          {current.gap && <p className="fr-notice">{current.gap}</p>}
          {current.support && <p>Supporting reference · {current.support}</p>}
          <details open><summary>How this was worked out</summary>{current.trace.map((t,i) => <p key={i}>{t}</p>)}</details>
          <button onClick={() => { setSelected(''); setAnswer(''); }}>Ask about the full report</button>
        </> : <p>Select a figure to see its source and calculation.</p>}
        <h3>Ask Chidi</h3>
        <div className="fr-actions">
          <button disabled={busy} onClick={() => void explain('Report summary',selected || undefined)}>{current ? 'Explain this figure' : 'Summarise report'}</button>
          <button disabled={busy} onClick={() => void explain('What is missing?')}>What is missing?</button>
        </div>
        <form className="fr-fields" onSubmit={e => {
          e.preventDefault(); void explain(String(new FormData(e.currentTarget).get('question')),selected || undefined);
        }}>
          <label>Question<input name="question" maxLength={800} required placeholder="Where did profit come from?" /></label>
          <button disabled={busy}>Ask</button>
        </form>
        {answer && <p role="status" className="fr-answer">{answer}</p>}
      </aside>
    </div>
    <h3>Finance review</h3>
    {!!row.pending || !!fails.length ? <p>Resolve the differences and missing inputs before approval. A reviewer can return this draft with a note.</p> : <p>Check the supporting records before signing off.</p>}
    {!!row.allowed.length && <>
      <label>Review note or source reference<input value={note} onChange={e => setNote(e.target.value)} maxLength={800} /></label>
      <div className="fr-actions">{row.allowed.map(a => a==='support' && (!current?.gap || current.amount===null) ? null :
        <button key={a} className={a==='submitted' || a==='approved' ? 'fr-primary' : ''} disabled={busy || !note.trim()}
          onClick={() => void act(a as keyof typeof labels)}>{labels[a as keyof typeof labels]}</button>)}</div>
    </>}
    {notice && <p role="alert">{notice}</p>}
    {row.history.map((h,i) => <p key={i}><strong>{h.action}</strong> · {new Date(h.at).toLocaleString('en-GB')} · {h.note}</p>)}
  </section>;
}

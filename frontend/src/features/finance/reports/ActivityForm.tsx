import { useState } from 'react';

import { capture, decide, errorText, naira, today, type Activity, type Month, type Options } from './service';

export function ActivityForm({ data, board, scope, period, reload }: {
  data: Options; board: Month; scope: string; period: string; reload: () => void;
}) {
  const [unit,setUnit] = useState(data.drivers[0]?.unit);
  const [error,setError] = useState('');
  const [saving,setSaving] = useState(false);
  const send = async (operation: () => Promise<unknown>) => {
    setSaving(true);
    try { await operation(); reload(); } catch (e) { setError(errorText(e)); } finally { setSaving(false); }
  };
  return <section><h2>Service activity</h2>
    <p>Record billable work once. Finance can compare checked fees with sales without counting them twice.</p>
    <details><summary>Record activity</summary>
      <form className="fr-fields" onSubmit={e => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const field = (key: string) => String(form.get(key) ?? '').trim();
        void send(() => capture(scope, { unit: field('unit') as Activity['unit'], service: field('service'),
          day: field('day'), quantity: field('quantity'), rate: field('rate') || null,
          reference: field('reference'), customer: field('customer'), evidence: field('evidence') }));
      }}>
        <label>Business unit<select name="unit" value={unit} onChange={e => setUnit(e.target.value)}>{data.drivers.map(d => <option key={d.unit}>{d.unit}</option>)}</select></label>
        <label>Service<select key={unit} name="service">{data.drivers.find(d=>d.unit===unit)?.services.map(s => <option key={s}>{s}</option>)}</select></label>
        <label>Date<input name="day" required type="date" min={period+'-01'} max={period===today().slice(0,7)?today():new Date(Date.UTC(Number(period.slice(0,4)),Number(period.slice(5)),0)).toISOString().slice(0,10)} /></label>
        <label>Customer<input name="customer" required maxLength={120} /></label>
        <label>Source reference<input name="reference" required maxLength={100} /></label>
        <label>Chargeable quantity<input name="quantity" type="number" min="0.0001" step="0.0001" required /></label>
        <label>Price in naira, if known<input name="rate" type="number" min="0" step="0.000001" /></label>
        <label>Calculation and price evidence<input name="evidence" required maxLength={400} /></label>
        <button disabled={saving}>Save activity</button>
      </form>
    </details>
    {error && <p role="alert">{error}</p>}
    {board.activity.length>100 && <p>Showing the latest 101 entries.</p>}
    {board.activity.map(a => <details key={a.id}><summary>{a.day} · {a.service} · {a.customer} · {naira(a.amount)} · {a.state}</summary>
      <p>{a.reference} · {a.quantity} × {a.rate ?? 'Price needed'} · {a.evidence}</p>
      {a.reason && <p>{a.reason}</p>}
      {a.can_review && <form className="fr-fields" onSubmit={e => {
        e.preventDefault();
        const note = String(new FormData(e.currentTarget).get('note'));
        const accept = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')==='accept';
        void send(() => decide(scope,a.id,accept,note));
      }}><label>Review note<input required name="note" maxLength={800} /></label>
        <button disabled={saving || a.rate===null} value="accept">Accept fee</button><button disabled={saving} value="return">Return for correction</button></form>}
    </details>)}
  </section>;
}

import { Button, Select, TextField } from '@/components';
import { useSearchParams } from 'next/navigation';
import { useState } from 'react';

import { capture, decide, errorText, naira, today, type Activity, type Month, type Options } from './service';

export function ActivityForm({ data, board, scope, period, reload }: {
  data: Options; board: Month; scope: string; period: string; reload: () => void;
}) {
  const [unit,setUnit] = useState(data.drivers[0]?.unit);
  const params = useSearchParams();
  const [service,setService] = useState('');
  const [error,setError] = useState('');
  const [saving,setSaving] = useState(false);
  const send = async (operation: () => Promise<unknown>) => {
    setSaving(true);
    try { await operation(); reload(); } catch (e) { setError(errorText(e)); } finally { setSaving(false); }
  };
  return <section id="activity"><h2>Service activity</h2>
    <p>Record billable work once. Finance can compare checked fees with sales without counting them twice.</p>
    <details open={params.get("activity")==="1"}><summary>Record activity</summary>
      <form className="fr-fields" onSubmit={e => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const field = (key: string) => String(form.get(key) ?? '').trim();
        void send(() => capture(scope, { unit: unit as Activity['unit'], service,
          day: field('day'), quantity: field('quantity'), rate: field('rate') || null,
          reference: field('reference'), customer: field('customer'), evidence: field('evidence') }));
      }}>
        <Select label="Business unit" value={unit} onChange={next=>{setUnit(next);setService('');}} placeholder="Choose unit" options={data.drivers.map(d=>({value:d.unit,label:d.unit}))} />
        <Select label="Service" value={service} onChange={setService} placeholder="Choose service" options={(data.drivers.find(d=>d.unit===unit)?.services??[]).map(s=>({value:s,label:s}))} />
        <TextField label="Date" name="day" required type="date" min={period+'-01'} max={period===today().slice(0,7)?today():new Date(Date.UTC(Number(period.slice(0,4)),Number(period.slice(5)),0)).toISOString().slice(0,10)} />
        <TextField label="Customer" name="customer" required maxLength={120} />
        <TextField label="Source reference" name="reference" required maxLength={100} />
        <TextField label="Chargeable quantity" name="quantity" type="number" min="0.0001" step="0.0001" required />
        <TextField label="Price in naira, if known" name="rate" type="number" min="0" step="0.000001" />
        <TextField label="Calculation and price evidence" name="evidence" required maxLength={400} />
        <Button type="submit" kind="start" disabled={saving || !service}>Save activity</Button>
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
      }}><TextField label="Review note" required name="note" maxLength={800} />
        <Button type="submit" disabled={saving || a.rate===null} value="accept">Accept fee</Button><Button type="submit" disabled={saving} value="return">Return for correction</Button></form>}
    </details>)}
  </section>;
}

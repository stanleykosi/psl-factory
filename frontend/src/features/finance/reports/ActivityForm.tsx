import { Button, Select, TextField, DateField } from '@/components';
import { useSearchParams } from 'next/navigation';
import { useState } from 'react';

import { capture, decide, errorText, naira, today, type Activity, type Month, type Options } from './service';

export function ActivityForm({ data, board, scope, period, reload }: {
  data: Options; board: Month; scope: string; period: string; reload: () => void;
}) {
  const [unit,setUnit] = useState(data.drivers[0]?.unit);
  const params = useSearchParams();
  const [service,setService] = useState('');
  const [day,setDay] = useState('');
  const [error,setError] = useState('');
  const [saving,setSaving] = useState(false);
  const reviews = board.activity.filter(a=>a.can_review).length;
  const lastDay = period===today().slice(0,7) ? today() : new Date(Date.UTC(Number(period.slice(0,4)),Number(period.slice(5)),0)).toISOString().slice(0,10);
  const direct = params.get('activity')==='1';
  const send = async (operation: () => Promise<unknown>) => {
    if (saving) return;
    setError('');
    setSaving(true);
    try { await operation(); reload(); } catch (e) { setError(errorText(e)); } finally { setSaving(false); }
  };
  return <details id="activity" open={direct || reviews>0}>
    <summary>Service evidence{reviews>0 ? ` · ${reviews} awaiting your review` : ''}</summary>
    <p>A checked fee supplies the quantity and price when a sale links to its reference. It does not create a second sale or an invoice.</p>
    <details open={direct}><summary>Supply a missing activity record</summary>
      <form className="fr-fields" onSubmit={e => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const field = (key: string) => String(form.get(key) ?? '').trim();
        void send(() => capture(scope, { unit: unit as Activity['unit'], service,
          day, quantity: field('quantity'), rate: field('rate') || null,
          reference: field('reference'), customer: field('customer'), evidence: field('evidence') }));
      }}>
        <Select label="Team providing the service" value={unit} onChange={next=>{setUnit(next);setService('');}} placeholder="Choose team" options={data.drivers.map(d=>({value:d.unit,label:d.unit}))} />
        <Select label="Service" value={service} onChange={setService} placeholder="Choose service" options={(data.drivers.find(d=>d.unit===unit)?.services??[]).map(s=>({value:s,label:s}))} />
        <DateField label="Date" value={day} onChange={setDay} unavailable={iso => iso < period+'-01' ? 'Before this month.' : iso > lastDay ? (period===today().slice(0,7) ? 'That day has not happened yet.' : 'After this month.') : undefined} />
        <TextField label="Customer" name="customer" required maxLength={120} />
        <TextField label="Source reference" name="reference" required maxLength={100} />
        <TextField label="Chargeable quantity" name="quantity" type="number" min="0.0001" step="0.0001" required />
        <TextField label="Price in naira, if known" name="rate" type="number" min="0" step="0.000001" />
        <TextField label="Calculation and price evidence" name="evidence" required maxLength={400} />
        <Button type="submit" kind="start" disabled={saving || !service || !day}>Save activity</Button>
      </form>
    </details>
    {error && <p role="alert">{error}</p>}
    {board.activity.length>100 && <p>Showing the latest 101 entries.</p>}
    {board.activity.map(a => <details key={a.id}><summary>{a.day} · {a.service} · {a.customer} · {naira(a.amount)} · {a.state}</summary>
      <p>{a.unit} · {a.reference} · {a.quantity} × {a.rate ?? 'Price needed'} · {a.evidence}</p>
      {a.rate===null && <p>A price is missing. Return this fee for correction and use a new reference for the corrected record.</p>}
      {a.state==='accepted' && <p>Link {a.reference} on the sales record for {a.customer} dated {a.day}.
        Leave quantity and price blank. If the reporting unit differs from {a.unit}, include the Finance classification reference for this sale.</p>}
      {a.reason && <p>{a.reason}</p>}
      {a.can_review && <form className="fr-fields" onSubmit={e => {
        e.preventDefault();
        const note = String(new FormData(e.currentTarget).get('note'));
        const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value');
        if (action!=='return' && action!=='accept') return;
        void send(() => decide(scope,a.id,action==='accept',note));
      }}><TextField label="Review note" required name="note" maxLength={800} />
        <Button type="submit" disabled={saving || a.rate===null} value="accept">Accept fee</Button><Button type="submit" disabled={saving} value="return">Return for correction</Button></form>}
    </details>)}
  </details>;
}

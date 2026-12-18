import { Button, Callout, DateField, Disclosure, MoneyField, Select, Table, Tag, TextField } from '@/components';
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
  const [rate,setRate] = useState<string|null>('');
  const [open,setOpen] = useState('');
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
  const chosen = board.activity.find(a=>String(a.id)===open);
  return <section id="activity" className="fr-section">
    <h2 className="fr-title">Service evidence{reviews>0 ? ` · ${reviews} awaiting your review` : ''}</h2>
    <p>A checked fee supplies the quantity and price when a sale links to its reference. It does not create a second sale or an invoice.</p>
    <Disclosure summary="Supply a missing activity record" defaultOpen={direct}>
      <form className="fr-stack" onSubmit={e => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const field = (key: string) => String(form.get(key) ?? '').trim();
        void send(() => capture(scope, { unit: unit as Activity['unit'], service,
          day, quantity: field('quantity'), rate: rate || null,
          reference: field('reference'), customer: field('customer'), evidence: field('evidence') }));
      }}>
        <Select label="Team providing the service" value={unit} onChange={next=>{setUnit(next);setService('');}} placeholder="Choose team" options={data.drivers.map(d=>({value:d.unit,label:d.unit}))} />
        <Select label="Service" value={service} onChange={setService} placeholder="Choose service" options={(data.drivers.find(d=>d.unit===unit)?.services??[]).map(s=>({value:s,label:s}))} />
        <DateField label="Date" value={day} onChange={setDay} unavailable={iso => iso < period+'-01' ? 'Before this month.' : iso > lastDay ? (period===today().slice(0,7) ? 'That day has not happened yet.' : 'After this month.') : undefined} />
        <TextField label="Customer" name="customer" required maxLength={120} />
        <TextField label="Source reference" name="reference" required maxLength={100} />
        <TextField label="Chargeable quantity" name="quantity" inputMode="decimal" pattern="[0-9]+([.][0-9]{1,4})?" title="A number, up to four decimal places" required />
        <MoneyField label="Price in naira, if known" optional value={rate} onChange={setRate} />
        <TextField label="Calculation and price evidence" name="evidence" required maxLength={400} />
        <Button type="submit" disabled={saving || !service || !day}>Save activity</Button>
      </form>
    </Disclosure>
    {error && <Callout kind="problem">{error}</Callout>}
    {board.activity.length>100 && <p>Showing the latest 101 entries.</p>}
    <Table caption="Service fees" rows={board.activity} rowKey={a=>String(a.id)} empty="No service fees are recorded for this month."
      rowState={a=>open===String(a.id) ? 'current' : undefined}
      columns={[
        {key:'day',header:'Date',cell:a=>a.day},
        {key:'service',header:'Service',cell:a=>a.service},
        {key:'customer',header:'Customer',cell:a=>a.customer},
        {key:'amount',header:'Amount',num:true,cell:a=>naira(a.amount)},
        {key:'state',header:'State',cell:a=><Tag tone={a.state==='accepted' ? 'done' : a.state==='returned' ? 'person' : 'waiting'}>{a.state}</Tag>},
        {key:'open',header:'Open',hideHeader:true,cell:a=><Button kind="secondary" size="sm" onClick={()=>setOpen(open===String(a.id) ? '' : String(a.id))}>
          {open===String(a.id) ? 'Close' : 'Open '+a.service}</Button>},
      ]} />
    {chosen && <ActivityDetail a={chosen} scope={scope} saving={saving} send={send} />}
  </section>;
}

function ActivityDetail({ a, scope, saving, send }: { a: Month['activity'][number]; scope: string; saving: boolean; send: (op: () => Promise<unknown>) => Promise<void> }) {
  return <div className="fr-stack">
      <p>{a.unit} · {a.reference} · {a.quantity} × {a.rate ?? 'Price needed'} · {a.evidence}</p>
      {a.rate===null && <p>A price is missing. Return this fee for correction and use a new reference for the corrected record.</p>}
      {a.state==='accepted' && <p>Link {a.reference} on the sales record for {a.customer} dated {a.day}.
        Leave quantity and price blank. If the reporting unit differs from {a.unit}, include the Finance classification reference for this sale.</p>}
      {a.reason && <p>{a.reason}</p>}
      {a.can_review && <form className="fr-stack" onSubmit={e => {
        e.preventDefault();
        const note = String(new FormData(e.currentTarget).get('note'));
        const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value');
        if (action!=='return' && action!=='accept') return;
        void send(() => decide(scope,a.id,action==='accept',note));
      }}><TextField label="Review note" required name="note" maxLength={800} />
        <div className="fr-actions"><Button type="submit" disabled={saving || a.rate===null} value="accept">Accept fee</Button>
        <Button type="submit" kind="secondary" disabled={saving} value="return">Return for correction</Button></div></form>}
  </div>;
}

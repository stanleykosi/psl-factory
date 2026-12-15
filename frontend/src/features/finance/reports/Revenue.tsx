'use client';

import { Select, DateField } from '@/components';
import { useCallback, useState } from 'react';
import { naira, options, today, tracker, useData } from './service';
import './reports.css';

export function Revenue() {
  const { data, error } = useData(options);
  const [day, setDay] = useState(today);
  const [scope, setScope] = useState('');
  const id = scope || data?.tracking[0]?.id;
  return <div className="fr">
    <header><div><span>Leadership / Nigeria time</span><h1>Daily revenue</h1></div>
      <div className="fr-fields">
        {data && data.tracking.length > 1 && <Select label="Organisation via workspace" value={id} placeholder="Choose a workspace" onChange={setScope}
          options={data.tracking.map(s => ({value:s.id,label:s.name+(s.sample ? ' (sample)' : '')}))} />}
        <DateField label="Activity date" value={day} onChange={setDay} unavailable={iso => iso > today() ? 'That day has not happened yet.' : undefined} />
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">Reading access…</p>}
    {data && !id && <p>This account does not have access to daily revenue.</p>}
    {id && day && <Day key={id+day} day={day} scope={id} />}
  </div>;
}

function Day({ scope, day }: { scope: string; day: string }) {
  const load = useCallback(() => tracker(scope, day), [scope, day]);
  const { data, error } = useData(load);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Checking activity…</p>;
  const high = Math.max(1, ...data.units.map(u => Number(u.total)));
  return <>
    <p className="fr-notice">Partial coverage · Only recorded activity is included. {data.unpriced === 1
      ? 'One entry still needs a price. '
      : data.unpriced > 1 ? data.unpriced + ' entries still need prices. ' : ''}
      Fees, invoices and payments can cover the same work. Read them separately.</p>
    <div className="fr-grid">{[
      ['Expected fees', data.generated], ['Fees checked by Finance', data.accepted],
      ['Invoices issued', data.issued], ['Payments confirmed', data.verified],
    ].map(([name, value]) => <div className="fr-metric" key={name}><span>{name}</span><strong>{naira(value)}</strong></div>)}</div>
    <section><h2>Sales in approved accounts</h2>
      {data.approved_sales ? <>
        <p>{data.approved_sales.workspace} · Report version {data.approved_sales.version}</p>
        <h3>{data.approved_sales.amount===null ? 'No sales recorded for this day' : naira(data.approved_sales.amount)}</h3>
        {data.approved_sales.units.map(unit=><p key={unit.name}>{unit.name} · {naira(unit.amount)}</p>)}
        <p>These earnings belong to the selected workspace. The service fees above may cover the same work.</p>
      </> : <p>No current approved sales breakdown for this workspace and month.</p>}
    </section>
    <section><h2>Fees by business unit</h2>
      <p>Expected fees use the quantity and price supplied. Finance records earnings separately in the monthly accounts.</p>
      {data.units.map(u => <div className="fr-unit" key={u.unit}>
        <strong>{u.unit}</strong><div className="fr-bar"><i style={{ width: (100 * Number(u.total) / high) + '%' }} /></div>
        <b>{naira(u.total)}</b>
        {!!u.absent.length && <small>No activity supplied for {u.absent.join(', ')}.</small>}
      </div>)}
    </section>
    <section><h2>Service activity</h2>
      {!data.entries.length && <p>No entries for this date. Select a day with recorded activity.</p>}
      {data.entries.map(row => <details key={row.id}><summary>{row.service} · {row.customer} · {naira(row.amount)} · {row.state}</summary>
        <p>{row.unit} / {row.reference} · {row.quantity} × {row.rate ?? 'Price needed'}</p>
        <p>{row.evidence}</p>{row.reason && <p>{row.reason}</p>}</details>)}
    </section>
  </>;
}

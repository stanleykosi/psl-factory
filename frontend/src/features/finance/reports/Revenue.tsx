'use client';

import { Breadcrumb, Callout, DateField, Disclosure, Loading, PageTitle, Panel, Select, Table, Tag } from '@/components';
import { useCallback, useState } from 'react';
import { naira, options, today, tracker, useData } from './service';
import './reports.css';

export function Revenue() {
  const { data, error } = useData(options);
  const [day, setDay] = useState(today);
  const [scope, setScope] = useState('');
  const id = scope || data?.tracking[0]?.id;
  return <div className="fr">
    <header className="fr-head">
      <PageTitle above={<Breadcrumb items={[{ label: 'Leadership', href: '/overview' }]} current="Nigeria time" />} size={34} phoneSize={26}>Daily revenue</PageTitle>
      <div className="fr-head__side">
        {data && data.tracking.length > 1 && <Select label="Organisation via workspace" value={id} placeholder="Choose a workspace" onChange={setScope}
          options={data.tracking.map(s => ({value:s.id,label:s.name+(s.sample ? ' (sample)' : '')}))} />}
        <DateField label="Activity date" value={day} onChange={setDay} unavailable={iso => iso > today() ? 'That day has not happened yet.' : undefined} />
      </div>
    </header>
    {error && <Callout kind="problem" announce={false}>{error}</Callout>}
    {!data && !error && <Loading>Reading access…</Loading>}
    {data && !id && <p>This account does not have access to daily revenue.</p>}
    {id && day && <Day key={id+day} day={day} scope={id} />}
  </div>;
}

function Day({ scope, day }: { scope: string; day: string }) {
  const load = useCallback(() => tracker(scope, day), [scope, day]);
  const { data, error } = useData(load);
  if (error) return <Callout kind="problem" announce={false}>{error}</Callout>;
  if (!data) return <Loading>Checking activity…</Loading>;
  const high = Math.max(1, ...data.units.map(u => Number(u.total)));
  return <>
    <Callout kind="warning" announce={false}><strong>Partial coverage</strong> · Only recorded activity is included. {data.unpriced === 1
      ? 'One entry still needs a price. '
      : data.unpriced > 1 ? data.unpriced + ' entries still need prices. ' : ''}
      Fees, invoices and payments can cover the same work. Read them separately.</Callout>
    <Table caption="Revenue measures for the day" rows={([
        ['Expected fees', data.generated], ['Fees checked by Finance', data.accepted],
        ['Invoices issued', data.issued], ['Payments confirmed', data.verified],
      ] as [string, string | null][])} rowKey={r=>r[0]} empty="No figures."
      columns={[{key:'name',header:'Measure',cell:r=>r[0]},{key:'value',header:'Amount',num:true,cell:r=>naira(r[1])}]} />
    <Panel head="Sales in approved accounts" headingLevel={2}><div className="fr-stack">
      {data.approved_sales ? <>
        <p>{data.approved_sales.workspace} · Report version {data.approved_sales.version}{data.approved_sales.provisional ? ' · Provisional' : ''}</p>
        <h3 className="fr-sub">{data.approved_sales.amount===null ? 'No sales recorded for this day' : naira(data.approved_sales.amount)}</h3>
        {data.approved_sales.units.map(unit=><p key={unit.name}>{unit.name} · {naira(unit.amount)}</p>)}
        <p>These earnings belong to the selected workspace. The service fees above may cover the same work.</p>
      </> : <p>No current approved sales breakdown for this workspace and month.</p>}
    </div></Panel>
    <Panel head="Fees by business unit" headingLevel={2}><div className="fr-stack">
      <p>Expected fees use the quantity and price supplied. Finance records earnings separately in the monthly accounts.</p>
      {data.units.map(u => <div className="fr-unit" key={u.unit}>
        <strong>{u.unit}</strong><div className="fr-bar"><i style={{ width: (100 * Number(u.total) / high) + '%' }} /></div>
        <b>{naira(u.total)}</b>
        {!!u.absent.length && <small>No activity supplied for {u.absent.join(', ')}.</small>}
      </div>)}
    </div></Panel>
    <Panel head="Service activity" headingLevel={2}>
      <Table caption="Service activity" rows={data.entries} rowKey={r=>String(r.id)} empty="No entries for this date. Select a day with recorded activity."
        columns={[
          {key:'service',header:'Service',cell:r=>r.service},
          {key:'customer',header:'Customer',cell:r=>r.customer},
          {key:'amount',header:'Amount',num:true,cell:r=>naira(r.amount)},
          {key:'state',header:'State',cell:r=><Tag tone={r.state==='accepted' ? 'done' : 'waiting'}>{r.state}</Tag>},
          {key:'more',header:'Details',cell:r=><Disclosure summary="Details">
            <p>{r.unit} · {r.reference} · {r.quantity} × {r.rate ?? 'Price needed'}</p>
            <p>{r.evidence}</p>{r.reason && <p>{r.reason}</p>}</Disclosure>},
        ]} />
    </Panel>
  </>;
}

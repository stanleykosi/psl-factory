'use client';

import './supportContract.css';
import { useEffect, useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import type { paths } from '@/api/live-schema';
import { Button, Panel, Segmented, Select, TextField, formatDateTime } from '@/components';
import { readPanel, type LineAdapter } from '@/features/workspace/adapter';
import { safeHref } from '@/features/work-item/live/model';

const route = '/api/v1/projects/{case_id}/delivery/{dossier_id}/support-contract';
type Resource = paths[typeof route];
type Data = Resource['get']['responses'][200]['content']['application/json'];
type Command = Resource['post']['requestBody']['content']['application/json'];
const states: Record<Data['state'], string> = {
  historical: 'Earlier handover retained in the project history',
  undecided: 'Waiting for PMO to check the contract',
  review_contract: 'The contract changed. Check the handover terms again.',
  direct: 'Direct handover to the client',
  awaiting_receipt: 'Waiting for the PM to confirm receipt',
  received: 'Support received the handover',
};

function ContractForm({ data, onSave }: { data: Data; onSave: (data: Data) => void }) {
  const [editing, setEditing] = useState(!data.terms || data.state === 'review_contract');
  const [required, setRequired] = useState<boolean | null>(data.terms?.required ?? null);
  const [timing, setTiming] = useState(data.terms?.timing ?? '');
  const [duration, setDuration] = useState(data.terms?.duration ?? '');
  const [startsOn, setStartsOn] = useState(data.terms?.starts_on ?? '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = { case_id: data.case_id, dossier_id: data.dossier_id };

  async function save(body: Command) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await call(liveApi.POST(route, { params: { path, ...csrfHeader }, body }));
      setEditing(false);
      onSave(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the handover. Refresh the page and try again.');
    } finally { setBusy(false); }
  }

  return <div className="contract-handover">
    <p role="status"><strong>{states[data.state]}</strong></p>
    {data.terms?.required && (!editing || !data.can_edit) && <dl>
      <dt>Support starts</dt><dd>{[data.terms.timing, data.terms.starts_on].filter(Boolean).join(' · ')}</dd>
      <dt>Support lasts</dt><dd>{data.terms.duration}</dd>
    </dl>}
    {data.receipt && <p>Confirmed by {data.receipt.by} on {formatDateTime(data.receipt.at)}.</p>}
    {data.hold && <p>{data.hold}</p>}
    {data.can_edit && !editing && <div className="contract-handover__actions">
      {data.can_confirm && <div><p>Confirm once the contract’s start condition has been met and Support has received the handover.</p>
        <Button kind="primary" disabled={busy} onClick={() => void save({ action:'receive', revision:data.revision, terms_id:data.terms!.id })}>Confirm Support received the handover</Button></div>}
      <Button kind="secondary" disabled={busy} onClick={() => setEditing(true)}>Change contract decision</Button>
    </div>}
    {data.can_edit && data.contract && editing && <form onSubmit={event => {
      event.preventDefault();
      if (required !== null && data.contract) void save({ action:'terms', revision:data.revision, ...data.contract, required,
        ...(required ? { timing:timing.trim(), duration:duration.trim(), starts_on:startsOn || null } : {}) });
    }}>
      <fieldset disabled={busy}>
        <legend id={'handover-route-'+data.dossier_id}>Does the signed contract include Support after handover?</legend>
        <Segmented labelledBy={'handover-route-'+data.dossier_id} value={required === null ? undefined : required ? 'yes' : 'no'}
          options={[{ value: 'no', label: 'No, hand directly to the client' }, { value: 'yes', label: 'Yes, Support takes over' }]}
          onChange={(v) => setRequired(v === 'yes')} />
      </fieldset>
      {required && <>
        <TextField label="When does Support start?" value={timing} maxLength={1000} onChange={e => setTiming(e.target.value)} />
        <TextField label="Start date, if the contract sets one" type="date" value={startsOn} onChange={e => setStartsOn(e.target.value)} />
        <TextField label="How long does Support last?" value={duration} maxLength={1000} required onChange={e => setDuration(e.target.value)} />
      </>}
      <div className="contract-handover__actions">
        <Button type="submit" kind="primary" disabled={busy || required === null || (required && (!(timing.trim() || startsOn) || !duration.trim()))}>Save contract decision</Button>
        {data.terms && <Button kind="secondary" type="button" disabled={busy} onClick={() => {
          setRequired(data.terms!.required); setDuration(data.terms!.duration); setTiming(data.terms!.timing); setStartsOn(data.terms!.starts_on ?? ''); setEditing(false);
        }}>Cancel</Button>}
      </div>
    </form>}
    {error && <p role="alert">{error}</p>}
    {(data.support_issues_active ?? data.state === 'received') && <div><h3>Support issues</h3>
      <p>Record Support issues in PMO’s shared Excel workbook. When Engineering is involved, add the Jira ticket to the same row.</p>
      {data.trackers.map((t,i) => <div key={i}><p>Tracker {t.state}{t.count !== null ? ' · '+t.count+(t.count === 1 ? ' issue row' : ' issue rows') : ''}{t.last_success ? ' · Last read '+formatDateTime(t.last_success) : ''}</p>
        {t.items.length > 0 && <details><summary>View tracker issues</summary>
          <ul>{t.items.map(item => {
            const link = safeHref(item.jira?.url);
            const opened = item.date_opened || item.date_opened_text;
            const closed = item.date_closed || item.date_closed_text;
            const meta = [
              item.module,
              item.issue_type,
              item.engineer_assigned,
              opened ? `Opened ${opened}` : null,
              closed ? `Closed ${closed}` : null,
              item.has_screenshot ? 'Screenshot' : null,
            ].filter(Boolean);
            return <li key={item.reference}><strong>{item.reference}</strong>
              {item.title ? <> · <strong>{item.title}</strong></> : null}
              {item.description && item.description !== item.title ? <> · {item.description}</> : null}
              {item.status && ' · '+item.status}
              {meta.length > 0 && <> ({meta.join(' · ')})</>}
              {item.jira && <> · {link
                ? <a href={link} target="_blank" rel="noreferrer">Engineering ticket {item.jira.key}</a>
                : <>Workbook ticket {item.jira.key} (link unavailable)</>}</>}
            </li>;
          })}</ul>
          {t.count !== null && t.count > t.items.length && <p>Showing {t.items.length} of {t.count} issues.</p>}
        </details>}</div>)}
      {!data.trackers.length && <p>No tracker updates are available to show for this project.</p>}
    </div>}
  </div>;
}

export function SupportContract({ caseId, dossierId, onSaved }: { caseId:string; dossierId:number; onSaved:()=>void }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void call(liveApi.GET(route, { params:{path:{case_id:caseId, dossier_id:dossierId}}, signal:controller.signal }))
      .then(value => { if (!controller.signal.aborted) { setData(value); setError(''); } })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [caseId, dossierId, attempt]);
  if (error) return <div role="alert">{error} <Button onClick={() => setAttempt(n=>n+1)}>Try again</Button></div>;
  return data ? <ContractForm key={data.revision} data={data} onSave={value => { setData(value); onSaved(); }} /> : <p>Loading handover…</p>;
}

export function ProjectHandover({ caseId, dossiers, onSaved }: { caseId:string; dossiers:{id:number;reference:string}[]; onSaved:()=>void }) {
  const [id,setId] = useState(dossiers[0]?.id);
  return <section id="support-handover"><Panel head="Contract and Support handover" headingLevel={2}>
    {dossiers.length > 1 && <Select label="Delivery" placeholder="Choose a delivery" value={id ? String(id) : undefined}
      options={dossiers.map(d=>({ value: String(d.id), label: d.reference }))} onChange={v=>setId(Number(v))} />}
    {id ? <SupportContract key={id} caseId={caseId} dossierId={id} onSaved={onSaved}/> : <p>Open a project delivery to record its handover route.</p>}
  </Panel></section>;
}

export const contractAdapter: LineAdapter<Data> = {
  key:'support-contract', read:ref=>readPanel<Data>(ref), sections:()=>[],
  Actions:({readback, reload})=><Panel head="Contract and Support handover"><ContractForm key={readback.revision} data={readback} onSave={()=>void reload()} /></Panel>
};

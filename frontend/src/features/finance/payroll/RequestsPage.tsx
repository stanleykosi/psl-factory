'use client';

// SCR-09 (/projects/<case_id>/payroll): the payroll requests of the project and the form that starts one. The page asks the API once
// for the list; a 403 or 404 on that read is the refusal, never an empty shell. "No payroll requests yet" and the start form are drawn
// only when the read answered 200. Provider names are typed (the API offers no list). The evidence is chosen from the read's `needs` (API 1.27); a read without that field keeps the typed number.
import { useRouter } from 'next/navigation';
import { useCallback, useState } from 'react';

import type { PayrollRequests } from '@/api/types';
import { Button, Callout, Link, Panel, Select, TextField, useToastWhen } from '@/components';

import { createRequest, readRequests } from './api';
import { useLoad, usePayrollWrites } from './hooks';
import { createBody, createHeld, emptyCreate, TEXT, type CreateForm } from './model';
import { PayrollFrame } from './PayrollFrame';

export function RequestsPage({ caseId }: { caseId: string }) {
  const router = useRouter();
  const read = useCallback(() => readRequests(caseId), [caseId]);
  const { state, reload, signedOut } = useLoad<PayrollRequests>(read);
  const writes = usePayrollWrites(caseId, reload);
  const [form, setForm] = useState<CreateForm>(emptyCreate);
  const set = (patch: Partial<CreateForm>) => setForm((f) => ({ ...f, ...patch }));
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);
  const mine = writes.notice?.scope === 'create' ? writes.notice : null;
  const field = (name: string) => (name === 'reference' && mine?.fields.reference && /use|exist/i.test(mine.fields.reference) ? TEXT.referenceUsed : mine?.fields[name]);
  const data = state.status === 'ready' ? state.data : null;
  const held = writes.locked.has('create') ? TEXT.uncertain : createHeld(form, data?.needs !== undefined);

  async function press() {
    if (!data || held !== null || writes.pending !== null) return;
    const body = createBody(form, data.revision);
    if (!body) return;
    const { outcome, result } = await writes.run(
      'create',
      () => createRequest(caseId, body),
      (made, fresh) => ((fresh as PayrollRequests).items.some((r) => r.id === made.request.id) ? 'The payroll request was created.' : null),
    );
    if (outcome === 'sent' && result) router.push(`/projects/${encodeURIComponent(caseId)}/payroll/${result.request.id}`);
  }

  return (
    <PayrollFrame caseId={caseId} load={state} signedOut={signedOut || writes.signedOut} title="Payroll inputs" current="Requests">
      {data && (
        <div className="pr-body">
          <div className="pr-main">
            <Panel head="Payroll requests" headingLevel={2} bodyClassName="pr-stack">
              {data.items.length === 0 ? (
                <p className="pr-line">{TEXT.noRequests}</p>
              ) : (
                <ul className="pr-list">
                  {data.items.map((r) => (
                    <li key={r.id} className="pr-card">
                      <h3 className="pr-title">{r.reference}</h3>
                      <p className="pr-line">
                        {r.period} · {r.currency} · {r.providers.join(' and ')}
                      </p>
                      <Link href={`/projects/${encodeURIComponent(caseId)}/payroll/${r.id}`}>Open {r.reference}</Link>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
          <div className="pr-aside">
            <Panel head="New payroll request" headingLevel={2} bodyClassName="pr-stack">
              <form
                className="pr-form"
                aria-label="New payroll request"
                onSubmit={(ev) => {
                  ev.preventDefault();
                  void press();
                }}
              >
                <TextField label="Reference" maxLength={160} value={form.reference} onChange={(ev) => set({ reference: ev.target.value })} error={field('reference')} />
                <TextField label="Entity" value={form.entity} onChange={(ev) => set({ entity: ev.target.value })} error={field('metadata.entity') ?? field('entity')} />
                <TextField label="Period" hint="Year and month, like 2026-10." placeholder="2026-10" value={form.period} onChange={(ev) => set({ period: ev.target.value })} error={field('metadata.period') ?? field('period')} />
                <TextField label="Currency" hint="Three capital letters, like NGN." maxLength={3} value={form.currency} onChange={(ev) => set({ currency: ev.target.value })} error={field('metadata.currency') ?? field('currency')} />
                <TextField label="First provider" value={form.providerA} onChange={(ev) => set({ providerA: ev.target.value })} error={field('metadata.providers') ?? field('providers')} />
                <TextField label="Second provider" value={form.providerB} onChange={(ev) => set({ providerB: ev.target.value })} />
                {data.needs === undefined ? (
                  <TextField label="Evidence number" hint="The number of the evidence record that backs this request." inputMode="numeric" value={form.evidenceId} onChange={(ev) => set({ evidenceId: ev.target.value })} error={field('evidence_id')} />
                ) : data.needs.length === 0 ? (
                  <p className="pr-line">{TEXT.noNeeds}</p>
                ) : (
                  <Select label="Payroll need" placeholder="Choose a recorded need" options={data.needs.map((n) => ({ value: String(n.id), label: `${n.kind.replace(/_/g, ' ')} · version ${n.version}` }))} value={form.evidenceId === '' ? undefined : form.evidenceId} onChange={(v) => set({ evidenceId: v })} error={field('evidence_id')} />
                )}
                {mine?.kind === 'error' && <Callout kind="problem">{mine.text}</Callout>}
                <div className="pr-buttons">
                  <Button type="submit" busy={writes.pending === 'create'} busyLabel="Sending…" disabled={held !== null || writes.pending !== null} reason={held}>
                    Start a payroll request
                  </Button>
                </div>
              </form>
            </Panel>
          </div>
        </div>
      )}
    </PayrollFrame>
  );
}

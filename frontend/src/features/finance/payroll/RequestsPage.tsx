'use client';

// SCR-09 (/projects/<case_id>/payroll): the payroll requests of the project and the form that starts one. The page asks the API once
// for the list; a 403 or 404 on that read is the refusal, never an empty shell. "No payroll requests yet" and the start form are drawn
// only when the read answered 200. The period is picked, the currency and providers are chosen from the ones this project's requests already use
// (the API offers no list, so the first request types its providers). The evidence is chosen from the read's `needs` (API 1.27); nothing types an evidence number.
import { useRouter } from 'next/navigation';
import { useCallback, useState } from 'react';

import type { PayrollRequests } from '@/api/types';
import { Button, Callout, Link, MonthField, Panel, Select, Table, TextField, useToastWhen } from '@/components';

import { createRequest, readRequests } from './api';
import { useLoad, usePayrollWrites } from './hooks';
import { createBody, createHeld, CURRENCY_WORDS, emptyCreate, needWords, TEXT, type CreateForm } from './model';
import { PayrollFrame } from './PayrollFrame';

export function RequestsPage({ caseId }: { caseId: string }) {
  const router = useRouter();
  const read = useCallback(() => readRequests(caseId), [caseId]);
  const { state, reload, signedOut, denyWrite } = useLoad<PayrollRequests>(read);
  const writes = usePayrollWrites(caseId, reload, denyWrite);
  const [form, setForm] = useState<CreateForm>(emptyCreate);
  const set = (patch: Partial<CreateForm>) => setForm((f) => ({ ...f, ...patch }));
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);
  const mine = writes.notice?.scope === 'create' ? writes.notice : null;
  const field = (name: string) => (name === 'reference' && mine?.fields.reference && /use|exist/i.test(mine.fields.reference) ? TEXT.referenceUsed : mine?.fields[name]);
  const data = state.status === 'ready' ? state.data : null;
  const held = writes.locked.has('create') ? TEXT.uncertain : data && data.needs === undefined ? TEXT.needsUnavailable : createHeld(form);
  const known = [...new Set(data?.items.flatMap((r) => r.providers) ?? [])];
  const currencies = [...new Set(['NGN', 'USD', ...(data?.items.map((r) => r.currency) ?? [])])];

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
              <Table
                caption="Payroll requests"
                empty={TEXT.noRequests}
                rows={data.items}
                rowKey={(r) => String(r.id)}
                columns={[
                  { key: 'reference', header: 'Request', cell: (r) => <strong>{r.reference}</strong> },
                  { key: 'period', header: 'Period', cell: (r) => r.period },
                  { key: 'currency', header: 'Currency', cell: (r) => CURRENCY_WORDS[r.currency] ?? r.currency },
                  { key: 'providers', header: 'Providers', cell: (r) => r.providers.join(' and ') },
                  { key: 'open', header: 'Open', hideHeader: true, cell: (r) => <Link href={`/projects/${encodeURIComponent(caseId)}/payroll/${r.id}`}>Open {r.reference}</Link> },
                ]}
              />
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
                <MonthField label="Period" value={form.period} onChange={(period) => set({ period })} error={field('metadata.period') ?? field('period')} />
                <Select label="Currency" placeholder="Choose a currency" options={currencies.map((c) => ({ value: c, label: CURRENCY_WORDS[c] ?? c }))} value={form.currency || undefined} onChange={(currency) => set({ currency })} error={field('metadata.currency') ?? field('currency')} />
                {known.length >= 2 ? (
                  <>
                    <Select label="First provider" placeholder="Choose a provider" options={known.map((p) => ({ value: p, label: p }))} value={form.providerA || undefined} onChange={(providerA) => set({ providerA })} error={field('metadata.providers') ?? field('providers')} />
                    <Select label="Second provider" placeholder="Choose a provider" options={known.map((p) => ({ value: p, label: p, disabledReason: p === form.providerA ? 'Already chosen as the first provider' : undefined }))} value={form.providerB || undefined} onChange={(providerB) => set({ providerB })} />
                  </>
                ) : (
                  <>
                    <TextField label="First provider" value={form.providerA} onChange={(ev) => set({ providerA: ev.target.value })} error={field('metadata.providers') ?? field('providers')} />
                    <TextField label="Second provider" value={form.providerB} onChange={(ev) => set({ providerB: ev.target.value })} />
                  </>
                )}
                {data.needs === undefined ? null : data.needs.length === 0 ? (
                  <p className="pr-line">{TEXT.noNeeds}</p>
                ) : (
                  <Select label="Payroll need" placeholder="Choose a recorded need" options={data.needs.map((n) => ({ value: String(n.id), label: `${needWords(n.kind)} · version ${n.version}` }))} value={form.evidenceId === '' ? undefined : form.evidenceId} onChange={(v) => set({ evidenceId: v })} error={field('evidence_id')} />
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

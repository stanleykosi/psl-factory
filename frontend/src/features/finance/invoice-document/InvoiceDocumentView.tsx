'use client';

// One invoice record as the printable document: the live GET /projects/{case_id}/billing-invoices/{invoice_id}. Access, the
// amount and every figure on the page are the server's; this page only lays them out.
import { useCallback, useEffect, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { LiveInvoice } from '@/api/types';
import { Link, Loading, PageTitle } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { InvoiceDocument } from './InvoiceDocument';
import { ClientDelivery } from './ClientDelivery';

type State = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; invoice: LiveInvoice };

export function InvoiceDocumentView({ caseId, invoiceId }: { caseId: string; invoiceId: number }) {
  return <InvoiceResource key={JSON.stringify([caseId, invoiceId])} caseId={caseId} invoiceId={invoiceId} />;
}

function InvoiceResource({ caseId, invoiceId }: { caseId: string; invoiceId: number }) {
  const [state, setState] = useState<State>({ status: 'loading' });
  const generation = useRef(0);
  const active = useRef<AbortController | null>(null);
  const deny = useCallback((error: ApiError) => {
    generation.current++;
    active.current?.abort();
    setState({ status: 'error', error });
  }, []);
  const reload = useCallback(async () => {
    const ticket = ++generation.current;
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    try {
      const invoice = await call(liveApi.GET('/api/v1/projects/{case_id}/billing-invoices/{invoice_id}', {
        params: { path: { case_id: caseId, invoice_id: invoiceId } }, signal: request.signal, cache: 'no-store',
      }));
      if (ticket !== generation.current) return;
      if (invoice.id !== invoiceId) throw new ApiError(404, 'not_found', 'wrong_invoice', 'Invoice unavailable.');
      setState({ status: 'ready', invoice });
    } catch (caught) {
      const error = caught instanceof ApiError ? caught : networkError();
      if (ticket === generation.current || [401, 403, 404].includes(error.status)) deny(error);
    }
  }, [caseId, invoiceId, deny]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
    return () => { generation.current++; active.current?.abort(); };
  }, [reload]);

  if (state.status === 'loading') return <Loading>Loading invoice…</Loading>;
  if (state.status === 'error') {
    if (state.error.kind === 'unauthenticated') return <SignedOutState pathname={`/finance/invoices/${caseId}/${invoiceId}`} />;
    return (
      <section>
        <PageTitle>We can’t show this invoice</PageTitle>
        <p>{state.error.kind === 'forbidden' || state.error.kind === 'not_found' ? 'It does not exist or you do not have access to it.' : 'We couldn’t verify the latest invoice. Reload to check its status.'}</p>
        <Link href={`/projects/${caseId}/money`} quiet>
          ← Money
        </Link>
      </section>
    );
  }
  return <>
    <div className="invdoc-toolbar">
      <Link href="/finance/payments" quiet>← Invoices and payments</Link>
      <Link href={`/projects/${caseId}/money`} quiet>Project money</Link>
    </div>
    <ClientDelivery key={`${caseId}/${invoiceId}`} caseId={caseId} invoice={state.invoice} reload={reload} onDenied={deny} />
    <InvoiceDocument invoice={state.invoice} />
  </>;
}

'use client';

// One invoice record as the printable document: the live GET /projects/{case_id}/billing-invoices/{invoice_id}. Access, the
// amount and every figure on the page are the server's; this page only lays them out.
import { useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { LiveInvoice } from '@/api/types';
import { Link, Loading, PageTitle } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { InvoiceDocument } from './InvoiceDocument';
import { ClientDelivery } from './ClientDelivery';

type State = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; invoice: LiveInvoice };

export function InvoiceDocumentView({ caseId, invoiceId }: { caseId: string; invoiceId: number }) {
  const [state, setState] = useState<State>({ status: 'loading' });
  useEffect(() => {
    let live = true;
    call(liveApi.GET('/api/v1/projects/{case_id}/billing-invoices/{invoice_id}', { params: { path: { case_id: caseId, invoice_id: invoiceId } } }))
      .then((invoice) => live && setState({ status: 'ready', invoice }))
      .catch((error) => live && setState({ status: 'error', error: error instanceof ApiError ? error : networkError() }));
    return () => {
      live = false;
    };
  }, [caseId, invoiceId]);

  if (state.status === 'loading') return <Loading>Loading invoice…</Loading>;
  if (state.status === 'error') {
    if (state.error.kind === 'unauthenticated') return <SignedOutState pathname={`/finance/invoices/${caseId}/${invoiceId}`} />;
    return (
      <section>
        <PageTitle>We can’t show this invoice</PageTitle>
        <p>{state.error.kind === 'forbidden' || state.error.kind === 'not_found' ? 'It does not exist or you do not have access to it.' : 'Nothing was changed. Try again in a moment.'}</p>
        <Link href={`/projects/${caseId}/money`} quiet>
          ← Money
        </Link>
      </section>
    );
  }
  const reload = async () => {
    const invoice = await call(liveApi.GET('/api/v1/projects/{case_id}/billing-invoices/{invoice_id}', {
      params: {path:{case_id:caseId,invoice_id:invoiceId}},
    }));
    setState({status:'ready',invoice});
  };
  return <>
    <div className="invdoc-toolbar">
      <Link href="/finance/payments" quiet>← Invoices and payments</Link>
      <Link href={`/projects/${caseId}/money`} quiet>Project money</Link>
    </div>
    <ClientDelivery key={`${caseId}/${invoiceId}`} caseId={caseId} invoice={state.invoice} reload={reload} />
    <InvoiceDocument invoice={state.invoice} />
  </>;
}

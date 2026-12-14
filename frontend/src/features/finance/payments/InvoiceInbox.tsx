'use client';

import Link from 'next/link';

import { Button } from '@/components';
import { coverageNotes, useWorkList, workHref } from '@/features/work-list';
import { SampleLabel } from '@/shell/SampleLabel';

// Work awaiting a decision or release can exist before there is anything to collect.
// The work item checks the latest permissions, version and delivery state on open.
export function InvoiceInbox() {
  const { state, retry, loadMore } = useWorkList({ queue: 'needs_me', line: 'pmo-finance/v1' });
  return (
    <section className="payments__card" aria-labelledby="invoice-inbox-title">
      <h2 className="payments__plain" id="invoice-inbox-title">Invoices that need you</h2>
      <p className="payments__plain">Open an invoice to review its figures. After approval, choose Issue invoice if prompted. Use Send invoice separately to email the client.</p>
      {state.status === 'loading' && <p role="status">Looking for invoices…</p>}
      {state.status === 'error' && (
        <p role="alert">
          We couldn’t load invoice work.{' '}
          <Button kind="link" onClick={() => void retry()}>Try again</Button>
        </p>
      )}
      {state.status === 'ready' && (
        <>
          {state.items.length > 0 ? (
            <ul className="payments__inbox">
              {state.items.map(row => (
                <li key={row.id}>
                  <Link href={workHref(row.id)}>{row.title}{row.reference ? ` · ${row.reference}` : ''}</Link>{' '}
                  <SampleLabel show={row.sample} />
                  <span>{row.status_label}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="payments__plain">No invoices found in this queue.</p>
          )}
          {coverageNotes(state.coverage, state.asOf).map(note => <p key={note} className="payments__coverage">{note}</p>)}
          {state.more !== 'done' && (
            <Button kind="link" disabled={state.more === 'loading'} onClick={() => void loadMore()}>
              {state.more === 'failed' ? 'Try loading more again' : 'Show more invoice work'}
            </Button>
          )}
        </>
      )}
      <Link href="/my-work?queue=active&line=pmo-finance%2Fv1">View all active invoice work</Link>
    </section>
  );
}

'use client';

// SCR-37 Payroll corrections (restricted), desktop and phone. Reads only what the API serves as the signed-in person: a 403 or 404
// shows one "not available to you" and nothing else. The list is the corrections waiting for this person; the decision panel and the
// Finance export section are in their own files.
import { type ComponentProps, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, EmptyState, PageTitle, Panel, Tag, PageGate } from '@/components';
import { SignedOutState, LoadingState } from '@/shell/FrameStates';

import { DecisionPanel } from './DecisionPanel';
import { ExportSection } from './ExportSection';
import { asOfLine, NO_ACCESS, pendingRows, type PendingRow } from './model';
import { useCorrections } from './useCorrections';

import './payroll-corrections.css';

function NoAccess() {
  return (
    <Panel>
      <PageTitle>{NO_ACCESS}</PageTitle>
    </Panel>
  );
}

function PayrollCorrectionsViewBody({ caseId }: { caseId: string }) {
  const { state, retry, reload, replaceAwaiting } = useCorrections(caseId);
  const [selected, setSelected] = useState<PendingRow | null>(null);
  const [lost, setLost] = useState<ApiError | null>(null);

  const path = `/finance/payroll/corrections/${caseId}`;
  const failure = lost ?? (state.status === 'error' ? state.error : null);
  if (failure?.kind === 'unauthenticated') return <SignedOutState pathname={path} />;
  if (failure?.kind === 'forbidden' || failure?.kind === 'not_found') return <NoAccess />;
  if (failure) {
    return (
      <div className="shell-errorcard" role="alert">
        <span>We couldn’t load this. Try again.</span>
        <div className="shell-errorcard__action">
          <Button kind="secondary" size="lg" onClick={() => (lost ? setLost(null) : retry())}>
            Try again
          </Button>
        </div>
      </div>
    );
  }
  if (state.status !== 'ready') return <LoadingState />;

  const { list, readAt, awaiting, refreshFailed } = state;
  const rows = pendingRows(list.pending_corrections);
  const open = selected ?? null;
  return (
    <div className={`pcorr${open ? ' pcorr--open' : ''}`}>
      <p className="pcorr-eyebrow">PAYROLL / CORRECTIONS · RESTRICTED</p>
      <PageTitle size={34} phoneSize={22}>
        Payroll corrections
      </PageTitle>
      <Callout kind="info">Restricted to HR roles and the named Finance reader.</Callout>
      {refreshFailed && <Callout kind="warning">We couldn’t refresh. This is the last list we loaded.</Callout>}
      <div className="pcorr-body">
        <section className="pcorr-listcol" aria-label="Corrections waiting for you">
          <p className="pcorr-asof">{asOfLine(readAt)}</p>
          {rows.length === 0 ? (
            awaiting.length === 0 && <EmptyState title="No corrections are waiting for you.">New requests appear here when HR receives them.</EmptyState>
          ) : (
            <ul className="pcorr-rows">
              {rows.map((r) => (
                <li key={r.id}>
                  <Button kind="bare" className={`pcorr-row${open?.id === r.id ? ' is-current' : ''}`} aria-current={open?.id === r.id ? 'true' : undefined} onClick={() => setSelected(r)}>
                    <span className="pcorr-row__title">{r.title}</span>
                    <span className="pcorr-muted">{r.requested}</span>
                    <Tag tone="waiting">Waiting for you</Tag>
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
        {open && (
          <aside className="pcorr-side">
            <DecisionPanel key={open.id} caseId={caseId} row={open} list={list} reload={reload} onAccessLost={setLost} onBack={() => setSelected(null)} />
          </aside>
        )}
      </div>
      {awaiting.map((item) => (
        <ExportSection key={item.workId} caseId={caseId} item={item} replace={replaceAwaiting} onAccessLost={setLost} />
      ))}
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function PayrollCorrectionsView(props: ComponentProps<typeof PayrollCorrectionsViewBody>) {
  return <PageGate key={props.caseId}><PayrollCorrectionsViewBody {...props} /></PageGate>;
}

'use client';

// F-108: the frame every payroll page shares. Until the first read answers 200 it draws one thing only: loading, the signed-out state,
// the refusal ("Payroll is restricted"), "not found" (the same words and layout for a missing record and one the person cannot see),
// or "Try again". No heading, count or control that implies content is drawn before the API admits the person.
import { usePathname } from 'next/navigation';
import type { ComponentProps, ReactNode } from 'react';

import { Breadcrumb, Button, Callout, Link, PageTitle, PageGate } from '@/components';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';

import type { Load } from './hooks';
import { refusalOf, TEXT } from './model';
import './payroll.css';

function PayrollFrameBody({ caseId, load, signedOut, title, sub, current, back, children }: { caseId: string; load: Load<unknown>; signedOut: boolean; title: string; sub?: string; current: string; back?: { label: string; href: string }; children: ReactNode }) {
  const pathname = usePathname();
  const crumb = (
    <div className="pr-crumb">
      <Breadcrumb items={[{ label: 'Projects', href: '/projects' }, ...(back ? [back] : [{ label: 'Payroll', href: `/projects/${encodeURIComponent(caseId)}/payroll` }])]} current={current} />
    </div>
  );
  if (signedOut) return <div className="pr-page"><SignedOutState pathname={pathname} /></div>;
  if (load.status === 'loading') return <div className="pr-page"><LoadingState /></div>;
  if (load.status === 'error') {
    const refusal = refusalOf(load.error);
    return (
      <div className="pr-page">
        {refusal === null ? (
          <div className="pr-stack">
            <Callout kind="problem">{TEXT.loadFailed}</Callout>
            <span>
              <Button kind="secondary" onClick={() => window.location.reload()}>
                Try again
              </Button>
            </span>
          </div>
        ) : (
          <div className="pr-stack">
            <Callout kind="warning">{load.error.code === 'run_mismatch' ? 'This matching run is unavailable for this work item.' : refusal === 'restricted' ? TEXT.restricted : TEXT.notFound}</Callout>
            <Link href={`/projects/${encodeURIComponent(caseId)}`}>Back to the project</Link>
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="pr-page">
      {crumb}
      <PageTitle size={34} phoneSize={22}>{title}</PageTitle>
      {sub && <p className="pr-sub">{sub}</p>}
      {children}
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function PayrollFrame(props: ComponentProps<typeof PayrollFrameBody>) {
  return <PageGate key={props.caseId}><PayrollFrameBody {...props} /></PageGate>;
}

/** A part's own refusal or failure, where the rest of the page loaded. */
export function PartNote({ error, restricted = TEXT.restricted }: { error: { kind: string }; restricted?: string }) {
  return <Callout kind="warning" announce={false}>{error.kind === 'forbidden' ? restricted : error.kind === 'not_found' ? TEXT.notFound : TEXT.loadFailed}</Callout>;
}

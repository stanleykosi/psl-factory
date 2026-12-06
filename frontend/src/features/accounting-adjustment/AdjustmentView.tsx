'use client';

// F-101B: one accounting adjustment (/projects/[caseId]/accounting-adjustments/[adjustmentId]), read only: reference, version, kind, its
// lines as the server sent them and the review state. No review form and no mapping control (no source supplies the role a review
// needs). A missing record and one that is not yours read the same, with no title.
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { type ComponentProps, useCallback, useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { LiveAdjustment } from '@/api/types';
import { Button, Callout, PageTitle, PageGate } from '@/components';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';

import { adjustmentModel, canRetry, failureText } from './model';
import './adjustment.css';

type Read = { status: 'loading' } | { status: 'ready'; data: LiveAdjustment } | { status: 'error'; error: ApiError };

function AdjustmentPageBody({ caseId, adjustmentId, workId }: { caseId: string; adjustmentId: number; workId: number | null }) {
  const pathname = usePathname();
  const [read, setRead] = useState<Read>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);

  const load = useCallback(() => call(liveApi.GET('/api/v1/projects/{case_id}/accounting-adjustments/{adjustment_id}', { params: { path: { case_id: caseId, adjustment_id: adjustmentId } } })), [caseId, adjustmentId]);
  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setRead({ status: 'ready', data }),
      (error) => live && setRead({ status: 'error', error: error instanceof ApiError ? error : networkError() }),
    );
    return () => {
      live = false;
    };
  }, [load, attempt]);

  if (read.status === 'loading') return <div className="adj-page"><LoadingState /></div>;
  if (read.status === 'error') {
    const text = failureText(read.error);
    if (text === null) return <div className="adj-page"><SignedOutState pathname={pathname} /></div>;
    return (
      <div className="adj-page">
        <Callout kind={read.error.kind === 'not_found' || read.error.kind === 'forbidden' ? 'warning' : 'problem'}>{text}</Callout>
        {canRetry(read.error) && (
          <span>
            <Button
              kind="secondary"
              onClick={() => {
                setRead({ status: 'loading' });
                setAttempt((n) => n + 1);
              }}
            >
              Try again
            </Button>
          </span>
        )}
      </div>
    );
  }

  const m = adjustmentModel(read.data);
  return (
    <div className="adj-page">
      <PageTitle size={34} phoneSize={22}>{m.reference}</PageTitle>
      <dl className="adj-facts">
        <div>
          <dt>Version</dt>
          <dd>{m.version}</dd>
        </div>
        <div>
          <dt>Kind</dt>
          <dd>{m.kind}</dd>
        </div>
        <div>
          <dt>Review</dt>
          <dd>{m.review}</dd>
        </div>
      </dl>
      <p className="adj-line">{m.evidence}</p>
      <section className="adj-block" aria-label="Lines">
        <h2 className="adj-head">Lines</h2>
        {m.lines.length === 0 ? (
          <p className="adj-line">No lines.</p>
        ) : (
          <ul className="adj-lines">
            {m.lines.map((l, i) => (
              <li key={i}>
                <span>{l.account}</span>
                <span className="adj-amount">{l.amount}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {workId !== null && (
        <p>
          <Link className="psl-link" href={`/work/${workId}`}>Back to the work item</Link>
        </p>
      )}
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function AdjustmentPage(props: ComponentProps<typeof AdjustmentPageBody>) {
  return <PageGate key={`${props.caseId}/${props.adjustmentId}`}><AdjustmentPageBody {...props} /></PageGate>;
}

'use client';

// SCR-18, HR's view (/projects/<case_id>/payroll/runs/<run_id>?work=<work_id> and .../inputs/<input_id>): the stage, the match counts
// (from the work item's own read, for the keys it sends) and the private rows. Each part answers by its own read: counts that came back
// 200 stay when the rows answer 403, and no count is worked out from rows. Rows, names and amounts live in this component's state only.
import { useCallback, useState } from 'react';

import type { PayrollOperations, PayrollWorkingRows } from '@/api/types';
import { Button, Callout, Panel, Table } from '@/components';

import { readOperations, readRows } from './api';
import { asError, useLoad } from './hooks';
import { matchCounts, parseId, runRowView, TEXT, type RunRowView } from './model';
import { NameChecks } from './NameChecks';
import { PartNote, PayrollFrame } from './PayrollFrame';
import { ApiError } from '@/api/errors';

export function RowsPage({ caseId, kind, idSegment, workSegment }: { caseId: string; kind: 'run' | 'input'; idSegment: string; workSegment: string | null }) {
  const id = parseId(idSegment);
  const workId = workSegment === null ? null : parseId(workSegment);
  const gone = useCallback(() => Promise.reject(new ApiError(404, 'not_found', 'not_found', TEXT.notFound)), []);
  const readR = useCallback(() => (id === null ? gone() : readRows(caseId, kind, id, 'all')), [caseId, kind, id, gone]);
  const rows = useLoad<PayrollWorkingRows>(readR);
  const readO = useCallback(() => (workId === null ? Promise.reject(new ApiError(0, 'bad_request', 'no_work', '')) : readOperations(workId)), [workId]);
  const ops = useLoad<PayrollOperations>(readO);
  const [more, setMore] = useState<{ rows: PayrollWorkingRows['rows']; next: number | null } | null>(null);
  const [moreFailed, setMoreFailed] = useState(false);
  const withOps = workSegment !== null;
  // with a work id the counts decide whether the page shows at all; without one the rows read does
  const frame = withOps ? ops.state : rows.state;
  const data = rows.state.status === 'ready' ? rows.state.data : null;
  const all = data ? [...data.rows, ...(more?.rows ?? [])] : [];
  const next = more ? more.next : (data?.next_page ?? null);
  const views = all.map(runRowView);
  const counts = ops.state.status === 'ready' ? matchCounts(ops.state.data) : null;

  async function showMore() {
    if (id === null || next === null) return;
    setMoreFailed(false);
    try {
      const page = await readRows(caseId, kind, id, 'all', next);
      setMore({ rows: [...(more?.rows ?? []), ...page.rows], next: page.next_page });
    } catch (error) {
      void asError(error);
      setMoreFailed(true);
    }
  }

  return (
    <PayrollFrame caseId={caseId} load={frame} signedOut={rows.signedOut || ops.signedOut} title={kind === 'run' ? 'Matching' : 'Imported rows'} sub={ops.state.status === 'ready' ? ops.state.data.finding : undefined} current={kind === 'run' ? 'Matching' : 'Rows'}>
      <div className="pr-body">
        <div className="pr-main">
          {withOps && ops.state.status === 'ready' && (
            <Panel head="Where the match stands" headingLevel={2} bodyClassName="pr-stack">
              {counts === null ? (
                <p className="pr-line">{TEXT.noCounts}</p>
              ) : (
                <dl className="pr-facts" aria-label="Match counts">
                  {counts.map((c) => (
                    <div key={c.label}>
                      <dt>{c.label}</dt>
                      <dd>{c.value}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </Panel>
          )}
          <Panel head="Rows" headingLevel={2} bodyClassName="pr-stack">
            {rows.state.status === 'loading' ? null : rows.state.status === 'error' ? (
              <PartNote error={rows.state.error} />
            ) : (
              <>
                <div className="pr-table-wrap">
                  <Table<RunRowView>
                    caption="Private rows"
                    rows={views}
                    rowKey={(r) => r.key}
                    empty="There are no rows to show."
                    columns={[
                      { key: 'staff', header: 'Staff', cell: (r) => r.employee },
                      { key: 'component', header: 'Component', cell: (r) => r.component },
                      { key: 'amount', header: 'Amount', num: true, cell: (r) => r.amount },
                      { key: 'unit', header: 'Business unit', cell: (r) => r.unit },
                      { key: 'result', header: 'Result', cell: (r) => r.result },
                    ]}
                  />
                </div>
                {next !== null && (
                  <div className="pr-buttons">
                    <Button kind="secondary" onClick={() => void showMore()}>
                      Show more rows
                    </Button>
                  </div>
                )}
                {moreFailed && <Callout kind="problem">We couldn’t load more rows. Try again.</Callout>}
              </>
            )}
          </Panel>
        </div>
        <div className="pr-aside">
          {kind === 'run' && id !== null && data && <NameChecks caseId={caseId} runId={id} rows={all} snapshotId={ops.state.status === 'ready' ? ops.state.data.selected.hr_snapshot_id : null} />}
        </div>
      </div>
    </PayrollFrame>
  );
}

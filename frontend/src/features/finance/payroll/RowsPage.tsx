'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import type { PayrollWorkingRows } from '@/api/types';
import { Button, Callout, Panel, Table } from '@/components';

import { readOperations, readRows } from './api';
import { asError, transient, useLoad, type Protect } from './hooks';
import { matchCounts, matchingRun, parseId, runRowView, TEXT, type RunRowView } from './model';
import { NameChecks } from './NameChecks';
import { PayrollFrame } from './PayrollFrame';

type Props = { caseId: string; kind: 'run' | 'input'; idSegment: string; workSegment: string | null };

export function RowsPage(props: Props) {
  return <PrivateRows key={JSON.stringify([props.caseId, props.kind, props.idSegment, props.workSegment])} {...props} />;
}

function mismatch() {
  return new ApiError(404, 'not_found', 'run_mismatch', 'This matching run is unavailable for this work item.');
}

function PrivateRows({ caseId, kind, idSegment, workSegment }: Props) {
  const id = parseId(idSegment);
  const workId = workSegment === null ? null : parseId(workSegment);
  const read = useCallback(async (protect: Protect) => {
    if (id === null) throw new ApiError(404, 'not_found', 'not_found', TEXT.notFound);
    if (workSegment !== null && (kind !== 'run' || workId === null)) throw mismatch();
    const [page, ops] = await Promise.all([
      protect(readRows(caseId, kind, id, 'all')),
      workId === null ? null : protect(readOperations(workId, id)),
    ]);
    if (page.record_id !== id || (ops && !matchingRun(ops, id, page.request_id))) throw mismatch();
    return { page, ops };
  }, [caseId, kind, id, workId, workSegment]);
  const { state, reload, signedOut, fail, pending } = useLoad(read);
  useEffect(() => {
    function refresh() {
      if (document.visibilityState !== 'hidden') void reload();
    }
    document.addEventListener('visibilitychange', refresh);
    return () => document.removeEventListener('visibilitychange', refresh);
  }, [reload]);
  const data = state.status === 'ready' ? state.data : null;
  const title = kind === 'run' ? 'Matching' : 'Imported rows';
  return (
    <PayrollFrame caseId={caseId} load={state} signedOut={signedOut} title={title} sub={data?.ops?.finding} current={title}>
      {data && id !== null && <RowDetails key={data.page.request_id} caseId={caseId} kind={kind} id={id}
        first={data.page} ops={data.ops} pending={pending} fail={fail} />}
    </PayrollFrame>
  );
}

function RowDetails({ caseId, kind, id, first, ops, pending, fail }: {
  caseId: string; kind: Props['kind']; id: number; first: PayrollWorkingRows;
  ops: Awaited<ReturnType<typeof readOperations>> | null; pending: boolean; fail: (error: ApiError) => void;
}) {
  const [more, setMore] = useState<{ first: PayrollWorkingRows; rows: PayrollWorkingRows['rows']; next: number | null } | null>(null);
  const [moreFailed, setMoreFailed] = useState(false);
  const [loading, setLoading] = useState<PayrollWorkingRows | null>(null);
  const generation = useRef(0);
  useEffect(() => () => { generation.current++; }, [first]);
  const extra = more?.first === first ? more : null;
  const all = [...first.rows, ...(extra?.rows ?? [])];
  const next = extra ? extra.next : first.next_page;
  const views = all.map(runRowView);
  const counts = ops ? matchCounts(ops, id) : null;

  async function showMore() {
    if (loading === first || pending || next === null) return;
    const ticket = ++generation.current;
    setLoading(first);
    setMoreFailed(false);
    try {
      const page = await readRows(caseId, kind, id, 'all', next);
      if (ticket !== generation.current) return;
      if (page.record_id !== id || page.request_id !== first.request_id) throw mismatch();
      setMore({ first, rows: [...(extra?.rows ?? []), ...page.rows], next: page.next_page });
    } catch (error) {
      if (ticket !== generation.current) return;
      if (transient(error)) setMoreFailed(true);
      else fail(asError(error));
    } finally {
      if (ticket === generation.current) setLoading(null);
    }
  }

  return (
      <div className="pr-body">
        <div className="pr-main">
          {ops && (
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
                    <Button kind="secondary" disabled={pending || loading === first} onClick={() => void showMore()}>
                      Show more rows
                    </Button>
                  </div>
                )}
                {moreFailed && <Callout kind="problem">We couldn’t load more rows. Try again.</Callout>}
          </Panel>
        </div>
        <div className="pr-aside">
          {kind === 'run' && ops && <NameChecks onDenied={fail} caseId={caseId} runId={id} rows={all} snapshotId={ops.selected.hr_snapshot_id} />}
        </div>
      </div>
  );
}

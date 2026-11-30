'use client';

// SCR-09: one input's counts and its problem rows ("rows need HR"), from the protected working-rows read. The counts and the rows are
// drawn only when that read answered 200; a refusal on it is said in its own words and shows nothing. Names, staff IDs and amounts
// stay in this component's state and go with it.
import { useCallback, useEffect } from 'react';

import type { PayrollWorkingRows } from '@/api/types';
import { Table, Tag } from '@/components';

import { readRows } from './api';
import { useLoad } from './hooks';
import { heldRowView, type HeldRowView } from './model';
import { PartNote } from './PayrollFrame';

export function InputRows({ caseId, inputId, provider, onReady }: { caseId: string; inputId: number; provider: string; onReady: (inputId: number, ready: number) => void }) {
  const read = useCallback(() => readRows(caseId, 'input', inputId, 'held'), [caseId, inputId]);
  const { state } = useLoad<PayrollWorkingRows>(read);
  const served = state.status === 'ready' ? state.data.ready : null;
  useEffect(() => {
    if (typeof served === 'number') onReady(inputId, served);
  }, [served, inputId, onReady]);
  if (state.status === 'loading') return null;
  if (state.status === 'error') return <PartNote error={state.error} restricted="The rows of this file aren’t available to you." />;
  const { total, ready, held } = state.data;
  const rows = state.data.rows.map((r) => ({ ...heldRowView(r), staff: r.employee }));
  return (
    <div className="pr-stack">
      <dl className="pr-facts" aria-label={`${provider} rows`}>
        <div>
          <dt>Rows</dt>
          <dd>{total}</dd>
        </div>
        <div>
          <dt>Problems</dt>
          <dd>{held}</dd>
        </div>
        <div>
          <dt>Checked</dt>
          <dd>{ready}</dd>
        </div>
      </dl>
      {rows.length > 0 && (
        <div className="pr-table-wrap">
          <Table<HeldRowView & { staff: string }>
            caption={`${rows.length} rows need HR before matching can finish`}
            rows={rows}
            rowKey={(r) => r.key}
            empty="No rows need HR."
            columns={[
              { key: 'row', header: 'Row', cell: (r) => r.row },
              { key: 'staff', header: 'Staff', cell: (r) => r.staff },
              { key: 'what', header: 'What is wrong', cell: (r) => <ul className="pr-what">{r.what.map((w, i) => <li key={i}>{w}</li>)}</ul> },
              { key: 'amount', header: 'Amount', num: true, cell: (r) => r.amount },
              { key: 'result', header: 'What happens', cell: (r) => <Tag tone="waiting">{r.result}</Tag> },
            ]}
          />
        </div>
      )}
    </div>
  );
}

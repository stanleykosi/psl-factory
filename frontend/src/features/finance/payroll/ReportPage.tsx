'use client';

// SCR-18, Finance's view (/projects/<case_id>/payroll/reports/<publication_id>): staff cost by business unit, the eligible total and
// the questions to HR. It reads the report and the questions only: never rows, name checks or HR snapshots. A business unit the API
// did not list is not drawn; an amount that is not a number reads "Unknown". There is no staff count and no name.
import { useCallback, useRef } from 'react';

import { ApiError } from '@/api/errors';
import type { PayrollReport } from '@/api/types';
import { Button, Panel, Table, useToastWhen } from '@/components';

import { acknowledgeReport, readReport } from './api';
import { useLoad, usePayrollWrites } from './hooks';
import { parseId, reportView, TEXT } from './model';
import { PayrollFrame } from './PayrollFrame';
import { Questions } from './Questions';

export function ReportPage(props: { caseId: string; publicationSegment: string }) {
  return <PrivateReport key={JSON.stringify([props.caseId, props.publicationSegment])} {...props} />;
}

function PrivateReport({ caseId, publicationSegment }: { caseId: string; publicationSegment: string }) {
  const id = parseId(publicationSegment);
  const read = useCallback(() => (id === null ? Promise.reject(new ApiError(404, 'not_found', 'not_found', TEXT.notFound)) : readReport(caseId, id)), [caseId, id]);
  const { state, reload, signedOut, denyWrite } = useLoad<PayrollReport>(read);
  const writes = usePayrollWrites(`${caseId}:report:${id}`, reload, denyWrite);
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);
  const report = state.status === 'ready' ? state.data : null;
  const revision = report?.revision;
  const checkedRevision = useRef<PayrollReport['revision'] | undefined>(undefined);
  const onQuestionsDenied = useCallback((error: ApiError) => {
    // Recheck aggregate access once. Questions can stay restricted after a successful report read.
    if (error.status !== 401 && checkedRevision.current === revision) return;
    checkedRevision.current = revision;
    denyWrite(error);
  }, [denyWrite, revision]);
  const view = report ? reportView(report) : null;

  async function acknowledge() {
    if (!report || id === null) return;
    await writes.run('acknowledge', () => acknowledgeReport(caseId, id, report.revision), (_made, fresh) => ((fresh as PayrollReport).receipt_id != null ? 'Your receipt was recorded.' : null));
  }

  return (
    <PayrollFrame caseId={caseId} load={state} signedOut={signedOut || writes.signedOut} title={view ? view.heading : 'Payroll report'} sub={TEXT.restrictedNote} current="Report">
      {report && view && id !== null && (
        <div className="pr-body">
          <div className="pr-main">
            <Panel head={`${view.heading}`} headingLevel={2} bodyClassName="pr-stack">
              <div className="pr-table-wrap">
                <Table<{ unit: string; amount: string }>
                  caption="Staff costs by business unit"
                  rows={view.rows}
                  rowKey={(r) => r.unit}
                  empty="No business units are listed."
                  columns={[
                    { key: 'unit', header: 'Business unit', cell: (r) => r.unit },
                    { key: 'amount', header: `Cost (${view.currency})`, num: true, cell: (r) => r.amount },
                  ]}
                  footer={['Total (eligible)', view.total]}
                />
              </div>
              {report.receipt_id !== null && <p className="pr-line">You confirmed you received this report.</p>}
              {report.can_acknowledge && (
                <div className="pr-buttons">
                  <Button busy={writes.pending === 'acknowledge'} busyLabel="Confirming…" disabled={writes.pending !== null || writes.locked.has('acknowledge')} reason={writes.locked.has('acknowledge') ? TEXT.uncertain : null} onClick={() => void acknowledge()}>
                    Confirm you received this report
                  </Button>
                </div>
              )}
              {writes.notice?.kind === 'error' && <p className="pr-line" role="alert">{writes.notice.text}</p>}
            </Panel>
          </div>
          <div className="pr-aside">
            <Questions onDenied={onQuestionsDenied} caseId={caseId} reportId={id} />
          </div>
        </div>
      )}
    </PayrollFrame>
  );
}

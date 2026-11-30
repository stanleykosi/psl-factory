// F-110: the payroll run (finance-payroll/v1, SCR-59 part 1). The work read lists two panels: `payroll-operations` (the run) and
// `payroll-recovery` (the earlier receipt of a withdrawn run). Writes are described in payrollRunModel.ts and drawn by PayrollRunActions.
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { PayrollRunActions } from './PayrollRunActions';
import { readPayrollRecovery, readPayrollRun } from './payrollRunApi';
import { payrollCommands, payrollSections, type Readback } from './payrollRunModel';

export const payrollRunAdapter: LineAdapter<Readback> = {
  key: 'payroll-operations',
  read: async (_ref, ctx) => {
    if (!ctx) throw new Error('The payroll page needs its work item.');
    return readPayrollRun(ctx.workId, ctx.caseId, ctx.state);
  },
  sections: payrollSections,
  commands: payrollCommands,
  Actions: PayrollRunActions,
};

/** Read only when the run was cancelled or needs follow-up; otherwise it draws nothing and asks nothing. */
export const payrollRecoveryAdapter: LineAdapter<Readback> = {
  key: 'payroll-recovery',
  read: async (_ref, ctx) => {
    if (!ctx) throw new Error('The payroll page needs its work item.');
    if (ctx.state !== 'cancelled' && ctx.state !== 'followup_needed') return { kind: 'recovery', previous: null, failed: false };
    return readPayrollRecovery(ctx.workId);
  },
  sections: payrollSections,
};

registerLineAdapter(payrollRunAdapter as LineAdapter);
registerLineAdapter(payrollRecoveryAdapter as LineAdapter);

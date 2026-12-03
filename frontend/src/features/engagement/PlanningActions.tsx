'use client';

// 3 Dec 2026: the planning page's one write: the PM records a department owner's decision, as it was reported (the owners have no
// sign-in). Who may record, and why a step is held, are the staff-records read's answers.
import { StaffRecordsSteps } from '@/features/staff-records/StaffRecordsSteps';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import type { PlanningReadback } from './planningModel';

export function PlanningActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<PlanningReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  return <StaffRecordsSteps staff={readback.staff} commands={commands} send={send} />;
}

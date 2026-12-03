'use client';

// 3 Dec 2026: the steps a work page records through their own subject (a planning department owner's decision, recorded by the
// PM; the leadership monthly review, recorded by the PMO Lead) with the block and form the change page uses. The proof choices are
// the project's own readable records the staff-records read lists. Nothing here decides who may record: the step says so.
import { proofLabel } from '@/features/projects/recordIssue';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { StaffRecordForm } from './StaffRecordForm';
import { StaffRecordsBlock } from './StaffRecordsBlock';
import { stepCommandId, type StaffRecords } from './staffRecords';

export function StaffRecordsSteps({ staff, commands, send }: {
  staff: StaffRecords | null | undefined;
  commands: CommandDescriptor[];
  send: ReturnType<typeof useWorkCommand>;
}) {
  const proofs = (staff?.proofs ?? []).map((p) => ({ id: p.id, label: proofLabel(p) }));
  return (
    <StaffRecordsBlock
      staff={staff}
      form={(step) => {
        const command = commands.find((c) => c.id === stepCommandId(step)) ?? null;
        return <StaffRecordForm step={step} command={command} send={send} proofs={proofs} blocked={command ? send.lockedReason(command.id) : null} />;
      }}
    />
  );
}

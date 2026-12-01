'use client';

// F-142: what the work pages say about steps staff record for someone with no login: for each step, its state, who may record it or
// why it is held, and the history ("Recorded by Tunde for Engineering Lead · 1 Dec, by email"). Read only; `children` is where a
// page puts its recording form for a step the person may record. A step that waits on a person who may not record it is never drawn
// as a dead button: the sentence says who can.
import type { ReactNode } from 'react';

import { Tag } from '@/components';

import { recordedLine, whoMayRecord, type StaffRecords, type StaffStep } from './staffRecords';

export function StaffRecordsBlock({ staff, form }: { staff: StaffRecords | null | undefined; form?: (step: StaffStep) => ReactNode }) {
  if (!staff || (staff.steps.length === 0 && staff.records.length === 0)) return null;
  return (
    <section className="wr-block" aria-label="Recorded for people without a login">
      <h3 className="wr-head">Recorded for people without a login</h3>
      {staff.steps.map((step) => {
        const why = whoMayRecord(step);
        return (
          <div key={step.key} className="wr-block" role="group" aria-label={step.label}>
            <h4 className="wr-sub">
              {step.label} <Tag tone="neutral">{step.status}</Tag>
            </h4>
            {why !== null && <p className="wr-line">{why}</p>}
            {form?.(step)}
          </div>
        );
      })}
      {staff.records.length > 0 && (
        <ul className="wr-block" aria-label="Recorded history">
          {staff.records.map((record) => (
            <li key={`${record.for_role}-${record.id}`} className="wr-line">
              {recordedLine(record)}
              {record.reported_by && <> · reported by {record.reported_by}</>}
              {record.evidence_id !== null && <> · proof no. {record.evidence_id}</>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

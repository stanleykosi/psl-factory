// F-112B: the notice, execution, go-live note and closure parts of a change on the live work item: the read-only sections and the
// descriptors of the five follow-through writes. Presentation only. "Delivered" is drawn only for a document with a receipt in the read;
// the read has no delivery time, no signer name and no per-step execution state, so none is drawn ("Unknown" stands in). No part says a
// deployment is authorised.
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

import { cancelOffered, deliveryWords, documentOf, EXECUTION_KINDS, FOLLOW_TEXT, type Purpose } from './changeBodies';
import { stepOf, TEXT, type Change, type Readback } from './changeModel';

export const FOLLOW_IDS = ['change.document_review', 'change.execution', 'change.close', 'change.operate_delivery', 'change.restart'];

const DOCUMENT_TITLE: Record<Purpose, string> = { notice: 'Change notice', go_live: 'Go-live note' };

function documentSection(c: Change, purpose: Purpose): Section {
  const doc = documentOf(c, purpose);
  const title = DOCUMENT_TITLE[purpose];
  const items: Item[] = doc
    ? [
        {
          id: `document-${doc.id}`,
          cells: [
            { column: 'delivery', tag: { label: deliveryWords(doc), tone: doc.receipt_ids.length > 0 ? 'verified' : 'uncertain' } },
            { column: 'receipts', text: doc.receipt_ids.length > 0 ? doc.receipt_ids.map((id) => `Receipt ${id}`).join(', ') : TEXT.notRecorded },
          ],
        },
      ]
    : [{ id: `no-${purpose}`, text: FOLLOW_TEXT.notDrafted }];
  return doc
    ? {
        key: `document-${purpose}`,
        kind: 'table',
        title,
        columns: [
          { key: 'delivery', label: 'Delivery', kind: 'tag' },
          { key: 'receipts', label: 'Receipts', kind: 'text' },
        ],
        items,
      }
    : { key: `document-${purpose}`, kind: 'text', title, items };
}

/** The sections of steps 2 to 5 that the stage reaches, in order; none for a stage before the notice or one outside the eight codes. */
export function followSections(rb: Readback): Section[] {
  const c = rb.change;
  const at = stepOf(c.stage);
  if (at === null || at < 1) return [];
  const out: Section[] = [documentSection(c, 'notice')];
  if (at === 2) {
    out.push({
      key: 'execution',
      kind: 'table',
      title: 'Execution',
      columns: [
        { key: 'step', label: 'Step', kind: 'text' },
        { key: 'state', label: 'Recorded', kind: 'text' },
      ],
      items: EXECUTION_KINDS.map(([kind, label]): Item => ({ id: kind, cells: [{ column: 'step', text: label }, { column: 'state', text: 'Unknown' }] })),
    });
  }
  if (at >= 3) out.push(documentSection(c, 'go_live'));
  if (c.jobs.length > 0) {
    out.push({
      key: 'jobs',
      kind: 'table',
      title: 'Delivery jobs',
      columns: [
        { key: 'job', label: 'Job', kind: 'text' },
        { key: 'status', label: 'Status', kind: 'text' },
      ],
      items: c.jobs.map((j): Item => ({ id: `job-${j.id}`, cells: [{ column: 'job', text: `Job ${j.id}` }, { column: 'status', text: j.status }] })),
    });
  }
  if (c.closure_id !== null) {
    out.push({ key: 'closure', kind: 'facts', title: 'Closure', items: [{ id: 'closed', label: 'Closed', value: `Closure ${c.closure_id}`, tag: { label: 'Closed', tone: 'verified' } }] });
  }
  return out;
}

/** The five descriptors; each is off with the read's reason when the read does not offer it. */
export function followCommands(rb: Readback, ctx: Pick<LineContext, 'workId' | 'revision'>): CommandDescriptor[] {
  const c = rb.change;
  const url = `/api/v1/work/${ctx.workId}/change`;
  const tokens = { expected_revision: c.expected_revision, case_revision: c.case_revision };
  const unknown = c.expected_revision == null || c.case_revision == null || ctx.revision === null ? TEXT.noToken : undefined;
  const base = { url, tokens, fixed: { change_version_id: c.change_version_id }, successStatuses: [201 as const] };
  const reason = (r: string | undefined) => (r ? { disabledReason: r } : {});
  const reviewable = c.documents.some((d) => d.verdicts.length > 0);
  return [
    makeCommand({ id: 'change.document_review', label: 'Record a review', ...base, ...reason(unknown ?? (reviewable ? undefined : 'No review is open to you.')) }),
    makeCommand({ id: 'change.execution', label: 'Record evidence', ...base, ...reason(unknown ?? (c.stage !== 'execution' ? 'Execution is not the current step.' : c.evidence.length === 0 ? FOLLOW_TEXT.noProof : undefined)) }),
    makeCommand({ id: 'change.close', label: 'Close the change', ...base, keyField: 'operation_key', ...reason(unknown ?? (c.can_close && c.closure_id === null ? undefined : 'The change can’t be closed yet.')) }),
    makeCommand({ id: 'change.operate_delivery', label: 'Update a delivery job', ...base, ...reason(unknown ?? (c.jobs.some((j) => j.can_retry || cancelOffered(j)) ? undefined : 'No delivery job can be changed.')) }),
    makeCommand({ id: 'change.restart', label: 'Restart', ...base, ...reason(unknown ?? (c.can_restart ? undefined : 'The change can’t be restarted.')) }),
  ];
}

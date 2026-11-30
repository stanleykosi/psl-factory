// F-105: the management accounts line (finance-accounts/v1, SCR-53). The work read lists one panel, `accounting`
// (GET /work/{id}/accounting). This adapter reads it, the current mapping when one is named, and, for a returned run, the evidence
// the intake read supplies. The board is chosen by the work item's served state, except a returned run, which `correction` decides
// (A8). It describes three writes (recheck reviewers, reassess, upload the corrected extract) and sends none; AccountingActions draws
// them. F-106 adds the five boards the read names (reviews, drafting, publishing, uncertain, verified: publishModel.ts) and the claim
// and decide of each review task; "Check what happened" stays the work item's own control.
import { call, liveApi } from '@/api/client';
import { formatDayTime } from '@/components';
import { makeCommand, readPanel, registerLineAdapter, type CommandDescriptor, type LineAdapter, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

import { AccountingActions } from './AccountingActions';
import { PUBLISH_TEXT, accountingBoard, publishSections, taskCommands } from './publishModel';
import { IDS, type AccountingRead, type ExtractRef, type MappingRead } from './model';

export type Readback = { work: AccountingRead; caseId: string; mapping: MappingRead | null; mappingFailed: boolean; extracts: ExtractRef[] };

export const HEADS = {
  processing: 'Chidi is investigating the accounts.',
  owner_needed: 'No one can review.',
  setup_needed: 'Calculation is held.',
  returned: 'Returned for rework.',
} as const;

const text = (id: string, value: string): Item => ({ id, text: value });
const said = (id: string, value: string | null | undefined): Item[] => (value && value.trim() !== '' ? [text(id, value)] : []);

/** The sections of the board the state names. An unknown state shows `finding` and `next_action` only; nothing is invented. */
export function accountingSections(r: Readback, ctx: Pick<LineContext, 'state'>): Section[] {
  const w = r.work;
  const next = said('next', w.next_action ? `Next: ${w.next_action}` : null);
  if (w.correction !== null) {
    const c = w.correction;
    return [
      { key: 'returned', kind: 'text', title: HEADS.returned, items: [text('reason', `“${c.status_reason}”`), ...(ctx.state === 'cancelled' ? [text('run', 'This run: stopped')] : []), ...next] },
      {
        key: 'scope',
        kind: 'facts',
        title: 'Declared scope',
        items: [
          { id: 'entity', label: 'Entity', value: c.entity },
          { id: 'period', label: 'Period', value: c.period },
          { id: 'currency', label: 'Currency', value: c.currency },
          { id: 'basis', label: 'Accounting basis', value: c.accounting_basis },
        ],
      },
    ];
  }
  if (accountingBoard(w) !== 'other') return publishSections(w);
  switch (ctx.state) {
    case 'processing':
      return [
        {
          key: 'investigating',
          kind: 'text',
          title: HEADS.processing,
          items: [...said('finding', w.finding), ...next, ...(w.calculated_at ? [text('calculated', `Calculated ${formatDayTime(w.calculated_at)}`)] : []), ...(r.mapping === null ? [text('ledger', 'Not posted to the ledger')] : [])],
        },
      ];
    case 'owner_needed':
      return [{ key: 'owner', kind: 'text', title: HEADS.owner_needed, items: [...said('finding', w.finding), ...next] }];
    case 'setup_needed': {
      const out: Section[] = [{ key: 'setup', kind: 'text', title: HEADS.setup_needed, items: [...said('finding', w.finding), ...next] }];
      if (w.setup_missing.length > 0) out.push({ key: 'missing', kind: 'facts', title: 'Missing settings', items: w.setup_missing.map((label, i) => ({ id: `m${i}`, label, value: 'Not set' })) });
      return out;
    }
    default: {
      const items = [...said('finding', w.finding), ...next];
      return items.length > 0 ? [{ key: 'state', kind: 'text', items }] : [];
    }
  }
}

const noToken = 'We don’t have this item’s current version yet. Reload and try again.';

/** Described, never sent. A token the read did not give stays null and disables the command. */
export function accountingCommands(r: Readback, ctx: Pick<LineContext, 'workId'>): CommandDescriptor[] {
  const w = r.work;
  const url = `/api/v1/work/${ctx.workId}/accounting`;
  const expected = w.expected_revision ?? null;
  const caseRevision = w.case_revision ?? null;
  const out: CommandDescriptor[] = [];
  if (w.can_recheck_reviewers) {
    out.push(makeCommand({ id: IDS.recheck, label: 'Recheck reviewers', url, tokens: { expected_revision: expected }, successStatuses: [200], disabledReason: expected === null ? noToken : undefined }));
  }
  if (w.can_reassess) {
    out.push(
      makeCommand({
        id: IDS.reassess,
        label: 'Reassess',
        url,
        tokens: { expected_revision: expected, case_revision: caseRevision },
        // adjustments belong to SCR-54 and are not chosen here (A4)
        fixed: { source_id: w.source_id, adjustment_ids: [] },
        successStatuses: [200],
        disabledReason: w.source_id === null ? PUBLISH_TEXT.noSource : expected === null || caseRevision === null ? noToken : undefined,
      }),
    );
  }
  out.push(...taskCommands(w));
  const c = w.correction;
  out.push(
    makeCommand({
      id: IDS.upload,
      label: 'Upload corrected extract',
      url: `${url}/corrected-extract`,
      tokens: { case_revision: caseRevision },
      action: null,
      fixed: c ? { head_id: c.head, decision_id: c.decision } : {},
      contentType: 'multipart/form-data',
      successStatuses: [201],
      disabledReason: c === null ? 'No corrected extract is being asked for.' : caseRevision === null ? noToken : undefined,
    }),
  );
  return out;
}

async function read(ref: { key: string; url: string }, ctx?: LineContext): Promise<Readback> {
  if (!ctx) throw new Error('The accounting page needs its work item.');
  const work = await readPanel<AccountingRead>(ref);
  const caseId = ctx.caseId;
  let mapping: MappingRead | null = null;
  let mappingFailed = false;
  if (work.mapping_id !== null) {
    try {
      mapping = await call(liveApi.GET('/api/v1/projects/{case_id}/accounting-mappings/{mapping_id}', { params: { path: { case_id: caseId, mapping_id: work.mapping_id } } }));
    } catch {
      mappingFailed = true;
    }
  }
  let extracts: ExtractRef[] = [];
  // the evidence a corrected extract may cite comes from the intake read; only a returned run asks for it
  if (work.correction !== null) {
    try {
      extracts = (await call(liveApi.GET('/api/v1/projects/{case_id}/accounting-intake', { params: { path: { case_id: caseId } } }))).extracts;
    } catch {
      extracts = [];
    }
  }
  return { work, caseId, mapping, mappingFailed, extracts };
}

export const accountingAdapter: LineAdapter<Readback> = {
  key: 'accounting',
  read,
  sections: accountingSections,
  commands: accountingCommands,
  Actions: AccountingActions,
};

registerLineAdapter(accountingAdapter as LineAdapter);

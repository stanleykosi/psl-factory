// F-103B: the cash forecast's writes, described (never sent: useWorkCommand sends) and the rules each form applies before a press.
// Tokens (expected_revision, case_revision) come from the forecast read, never from the form; a null token keeps null and holds
// every control with one reason. The page has no rule about who may act: it offers a control from what the read lists
// (review_roles, disclosure, jobs, can_retry, can_operate) and the server answers the rest. Amounts are typed text, never computed.
import type { LiveForecast, LiveForecastMonth } from '@/api/types';
import { formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';

import { entryText } from './labels';

/** A record id chosen from a served list (evidence, actual, oracle, decision): an id, never an amount. */
const recordId = (value: string): number => parseInt(value, 10);

export const IDS = {
  review: 'forecast.review',
  groupReview: 'forecast.group_review',
  actual: 'forecast.actual',
  match: 'forecast.match',
  unmatched: 'forecast.leave_unmatched',
  disclosure: 'forecast.disclosure',
  observe: 'forecast.observe',
  operate: 'forecast.operate',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

export const TEXT = {
  loading: 'This page can’t be changed until it has finished loading.',
  locked: 'Check the page before trying again.',
  noEvidence: 'No evidence is on file for this work yet.',
  ownRecord: 'The forecast’s own calculation is kept as the record for this decision.',
  evidenceFailed: 'We couldn’t load the evidence on file.',
  evidenceLoading: 'Loading the evidence on file…',
  groupNotSent: 'Sending this for review does not send anything to the group.',
  notResent: 'Nothing has been resent from this page.',
  recordFirst: 'Record what happened first.',
  alreadyDone: 'It was recorded as delivered.',
  noRetry: 'This delivery can’t be retried now.',
  noCancel: 'This delivery can’t be cancelled now.',
} as const;

export const NOTE_LIMIT = 4000;
export const REASON_LIMIT = 2000;

/** The roles the contract lists, for the disclosure's reviewer and publisher roles only (a verdict's role comes from the read). */
export const ROLES = [
  'HR', 'PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Product', 'Product Owner', 'Engineering', 'Engineering Lead', 'Security Manager', 'Client', 'QA',
  'PMO', 'CTO', 'Security Lead', 'Finance', 'BaaS', 'Data', 'Legal', 'Support', 'Reconciliation', 'Process User', 'Automation Team',
] as const;
export const DISCLOSURE_FIELDS = ['kind', 'amount', 'expected_on', 'original_due', 'commitment', 'residual', 'matched'] as const;
export const DISCLOSURE_METADATA = ['entity', 'currency', 'basis', 'as_of'] as const;

const present = (v: number | null | undefined): v is number => typeof v === 'number';

/** The forecast's two tokens, or null when either is unknown. */
const tokensOf = (f: LiveForecast) => ({ expected_revision: f.expected_revision, case_revision: f.case_revision });
const tokensMissing = (f: LiveForecast) => !present(f.expected_revision) || !present(f.case_revision);
const heldOn = (f: LiveForecast) => (tokensMissing(f) ? { disabledReason: TEXT.loading } : {});

const FINISHED_JOB = new Set(['delivered', 'confirmed', 'cancelled', 'canceled', 'failed', 'completed']);
export const jobFinished = (status: string) => FINISHED_JOB.has(status.toLowerCase());

/** The jobs a person may record what happened for: those not finished, or all of them while the recorded outcome is unknown. */
export function observableJobs(f: LiveForecast): LiveForecast['jobs'] {
  return f.jobs.filter((j) => j.status !== 'held' && j.status !== 'pending' && j.status !== 'confirmed' && (f.observation?.outcome === 'unknown' || !jobFinished(j.status)));
}

export const groupReview = (f: LiveForecast) => f.audience === 'group' && f.stage === 'group_review';
export const showsReview = (f: LiveForecast) => f.review_roles.length > 0 && (groupReview(f) ? present(f.version_id) : (f.result !== null || f.stage === 'rework') && present(f.run_id));
export const showsActuals = (f: LiveForecast) => f.audience !== 'group' && Array.isArray(f.result?.periods) && f.result.periods.length > 0 && present(f.scenario_id);
export const showsDisclosure = (f: LiveForecast) => f.disclosure != null && present(f.run_id);

/** Every command the forecast page may send, as the read describes it. The leave-unmatched route carries the month: see `leaveUnmatchedCommand`. */
export function forecastCommands(f: LiveForecast, ctx: { workId: number }): CommandDescriptor[] {
  if (f.result !== null && !Array.isArray(f.result?.periods)) return [];
  const out: CommandDescriptor[] = [];
  const url = `/api/v1/work/${ctx.workId}/forecast`;
  const base = { tokens: tokensOf(f), successStatuses: [201] as (200 | 201)[], ...heldOn(f) };
  if (showsReview(f)) {
    out.push(
      groupReview(f)
        ? makeCommand({ id: IDS.groupReview, label: 'Group review', url, ...base, fixed: { scenario_id: f.scenario_id, version_id: f.version_id } })
        : makeCommand({ id: IDS.review, label: 'Review', url, ...base, fixed: { scenario_id: f.scenario_id, run_id: f.run_id } }),
    );
  }
  if (showsActuals(f)) {
    out.push(
      makeCommand({ id: IDS.actual, label: 'Record actual', url, ...base, fixed: { scenario_id: f.scenario_id, lot_id: null } }),
      makeCommand({ id: IDS.match, label: 'Match', url, ...base, fixed: { scenario_id: f.scenario_id } }),
    );
  }
  if (showsDisclosure(f)) {
    out.push(
      makeCommand({ id: IDS.disclosure, label: 'Send for group review', url: `${url}/disclosure`, ...base, action: null, fixed: { run_id: f.run_id, base_configuration: f.disclosure!.configuration_id } }),
    );
  }
  if (observableJobs(f).length > 0) {
    out.push(makeCommand({ id: IDS.observe, label: 'Record what happened', url: `${url}/observations`, ...base, successStatuses: [200], action: null, contentType: 'multipart/form-data' }));
  }
  if (f.jobs.length > 0) {
    out.push(makeCommand({ id: IDS.operate, label: 'Confirm', url: `${url}/lifecycle`, ...base, successStatuses: [200], action: 'operate' }));
  }
  return out;
}

const MONTH = /^\d{4}-\d{2}$/;

/** The leave-unmatched write for one month (the month is in the route); none for a value that is not a month. */
export function leaveUnmatchedCommand(f: LiveForecast, ctx: { workId: number }, month: string): CommandDescriptor | null {
  if (!MONTH.test(month)) return null;
  return makeCommand({ id: IDS.unmatched, label: 'Leave unmatched', url: `/api/v1/work/${ctx.workId}/forecast/actuals/${month}`, tokens: tokensOf(f), successStatuses: [201], action: null, ...heldOn(f) });
}

// ---- what each form sends (the inputs; the descriptor adds the action, the tokens and the ids the read supplies) ----

export const reviewInputs = (v: { role: string; verdict: string; evidence: string; note: string }, group: boolean) =>
  group || v.evidence === ''
    ? { role: v.role, verdict: v.verdict, reason: v.note }
    : { role: v.role, verdict: v.verdict, evidence_id: recordId(v.evidence), reason: v.note };
export const matchInputs = (v: { itemKey: string; actual: string; amount: string; evidence: string }, operationKey: string) => ({
  item_key: v.itemKey,
  actual_id: recordId(v.actual),
  amount: v.amount,
  operation_key: operationKey,
  evidence_id: recordId(v.evidence),
});
export const actualInputs = (v: { evidence: string }) => ({ evidence_id: recordId(v.evidence) });
export const unmatchedInputs = (v: { itemKey: string; actual: string; reason: string }) => ({ item_key: v.itemKey, actual_id: recordId(v.actual), reason: v.reason });
export const observeInputs = (v: { jobId: number; outcome: string; proof: File | null }) => ({ job_id: v.jobId, outcome: v.outcome, proof: v.proof });
export const operateInputs = (v: { jobId: number; operation: 'retry' | 'cancel'; reason: string }) => ({ job_id: v.jobId, operation: v.operation, reason: v.reason });

export type DisclosureState = {
  rows: string[];
  fields: string[];
  metadata: string[];
  recipients: number[];
  oracle: string;
  decision: string;
  reviewerRoles: string[];
  publisherRoles: string[];
  allowPreparerReview: boolean;
  effectiveFrom: string;
};

/** The ISO date-time of a typed local date-time, or null when it is not one. */
export function effectiveIso(typed: string): string | null {
  if (typed.trim() === '') return null;
  const date = new Date(typed);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export const disclosureInputs = (v: DisclosureState) => ({
  rows: v.rows,
  fields: v.fields,
  metadata: v.metadata,
  recipients: v.recipients,
  reviewer_roles: v.reviewerRoles,
  publisher_roles: v.publisherRoles,
  allow_preparer_review: v.allowPreparerReview,
  oracle: recordId(v.oracle),
  decision: recordId(v.decision),
  effective_from: effectiveIso(v.effectiveFrom),
});

/** The disclosure's starting state: what the group's current version selects, limited to what the read offers. Nothing else is ticked. */
export function startingDisclosure(d: NonNullable<LiveForecast['disclosure']>): DisclosureState {
  const offered = disclosureRows(d);
  return {
    rows: d.selected_rows.map((r) => entryText(r, '')).filter((r) => offered.includes(r)),
    fields: d.selected_fields.filter((x) => (DISCLOSURE_FIELDS as readonly string[]).includes(x)),
    metadata: d.selected_metadata.filter((x) => (DISCLOSURE_METADATA as readonly string[]).includes(x)),
    recipients: [],
    oracle: '',
    decision: '',
    reviewerRoles: [],
    publisherRoles: [],
    allowPreparerReview: false,
    effectiveFrom: '',
  };
}

/** The row keys the read lists, as the page's words (a key only; a staff name or pay figure in an object is never read). */
export function disclosureRows(d: NonNullable<LiveForecast['disclosure']>): string[] {
  return [...new Set((d.row_keys as unknown[]).map((r) => entryText(r, '')).filter((r) => r !== ''))];
}

/** A choice (oracle or decision) as its label, from what the API sent only. */
export const choiceLabel = (c: { id: number; version: number; kind: string }) => `${c.kind} version ${c.version}`;

// ---- holds: the reason a send button stays off, or null ----

export const noteHeld = (note: string) => (note.trim() === '' ? 'Write a note first.' : note.length > NOTE_LIMIT ? `The note is over ${NOTE_LIMIT} characters.` : null);
export const reasonHeld = (reason: string) => (reason.trim() === '' ? 'Say why first.' : reason.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null);

// The evidence is optional: with none chosen, the server keeps the forecast's own calculation as the record the decision rests on.
export function reviewHeld(v: { role: string; evidence: string; note: string }): string | null {
  if (v.role === '') return 'Choose the role you are reviewing as.';
  return noteHeld(v.note);
}

const AMOUNT = /^\d+(\.\d{1,2})?$/;
/** The amount as typed must be a plain decimal; it is never rounded or filled in. */
export const amountHeld = (amount: string) => (AMOUNT.test(amount) ? null : 'Type the amount as a number, for example 1000000.00.');

export function matchHeld(v: { actual: string; amount: string; evidence: string }): string | null {
  if (v.actual === '') return 'Choose the actual to match.';
  const amount = amountHeld(v.amount);
  if (amount) return amount;
  return v.evidence === '' ? 'Choose the evidence this rests on.' : null;
}
export const actualHeld = (v: { evidence: string }) => (v.evidence === '' ? 'Choose the evidence this rests on.' : null);
export const unmatchedHeld = (v: { actual: string; reason: string }) => (v.actual === '' ? 'Choose the actual.' : reasonHeld(v.reason));

export function disclosureHeld(v: DisclosureState): string | null {
  if (v.rows.length === 0) return 'Choose at least one row.';
  if (v.fields.length === 0) return 'Choose at least one field.';
  if (v.recipients.length === 0) return 'Choose at least one recipient.';
  if (v.oracle === '') return 'Choose the independent check.';
  if (v.decision === '') return 'Choose the decision rule.';
  if (v.reviewerRoles.length === 0) return 'Choose at least one reviewer role.';
  if (v.publisherRoles.length === 0) return 'Choose at least one publisher role.';
  return effectiveIso(v.effectiveFrom) === null ? 'Enter when it takes effect.' : null;
}

export const PROOF_NEEDED = 'Add the proof file for this outcome.';
export function observeHeld(v: { outcome: string; proof: File | null }): string | null {
  if (v.outcome === '') return 'Choose what happened.';
  return v.outcome === 'delivered' && v.proof === null ? PROOF_NEEDED : null;
}

/** Only uncertain deliveries need an observation before the operator can act. */
export function operateHeld(f: LiveForecast, job: LiveForecast['jobs'][number], operation: 'retry' | 'cancel'): string | null {
  if (job.status !== 'held' && job.status !== 'pending') {
    if (f.observation === null) return TEXT.recordFirst;
    if (operation === 'retry' && f.observation.outcome === 'delivered') return TEXT.alreadyDone;
  }
  if (operation === 'retry') return job.can_retry ? null : TEXT.noRetry;
  return job.can_operate ? null : TEXT.noCancel;
}

// ---- the evidence the work holds (GET /work/{id}/history?kind=evidence) ----

export type EvidenceChoice = { id: number; label: string };

/** Rows that carry an evidence id, once each, labelled by time, station and status (never by id alone). */
export function evidenceChoices(items: { at: string; station: string; status: string; evidence_id?: number | null }[]): EvidenceChoice[] {
  const seen = new Set<number>();
  const out: EvidenceChoice[] = [];
  for (const row of items) {
    const id = row.evidence_id;
    if (typeof id !== 'number' || seen.has(id)) continue;
    seen.add(id);
    out.push({ id, label: `${formatDayTime(row.at)} · ${row.station} · ${row.status}` });
  }
  return out;
}

export type MonthRead = LiveForecastMonth;

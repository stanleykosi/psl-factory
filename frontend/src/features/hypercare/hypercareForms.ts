// F-115B: the two hypercare forms' words, validation and request bodies. Presentation and shape only: whether a person may log an
// observation or draft criteria is the stability read's answer (observation_owners, can_draft_criteria), and nothing is prefilled.
import type { CommandDescriptor, LineContext } from '@/features/workspace/adapter';
import { makeCommand } from '@/features/workspace/adapter';

import { criteriaOf, type Stability } from './hypercareModel';
import { ruleText, type Metric } from './hypercareLabels';

export const OBSERVE_ID = 'hypercare.observe';
export const CRITERIA_ID = 'hypercare.criteria';
export const REVIEW_ID = 'hypercare.review';
export const FORM_IDS = [OBSERVE_ID, CRITERIA_ID, REVIEW_ID];

export const TEXT = {
  noVersion: 'We don’t have this item’s current version yet. Reload and try again.',
  noProof: 'No proof is on this project yet.',
  noPolicyProof: 'Add a policy decision to this project first.',
  keyPattern: 'Use lower-case letters, digits and underscores, starting with a letter.',
  duplicate: 'Each metric needs its own name for this owner.',
  locked: 'Check the page before trying again.',
} as const;

export const OWNERS = ['Engineering', 'Infrastructure'] as const;
export const OPERATORS = [
  { value: 'lte', label: 'At most' },
  { value: 'gte', label: 'At least' },
  { value: 'eq', label: 'Exactly' },
] as const;
export const REFERENCE_LIMIT = 240;
export const KEY = /^[a-z][a-z0-9_]{0,39}$/;
export const MAX_METRICS = 20;
export const MAX_HOURS = 87600;
export const UNIT_LIMIT = 40;

const NUMBER = /^-?\d+(\.\d+)?([eE][-+]?\d+)?$/;
/** A finite number typed as text; empty or anything else is null. */
export const parseNumber = (text: string): number | null => {
  const t = text.trim();
  if (!NUMBER.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
};

/** The value of a datetime-local field as an ISO time with an offset; null when empty or not a date. */
export const isoOf = (local: string): string | null => {
  if (local.trim() === '') return null;
  const d = new Date(local);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
};

const proofLabel = (p: { kind: string; version: number }) => `${p.kind.replaceAll('_', ' ')}, version ${p.version}`;
export const proofOptions = (s: Pick<Stability, 'proofs'>, kind?: string) =>
  s.proofs.filter((p) => !kind || p.kind === kind).map((p) => ({ value: String(p.id), label: proofLabel(p) }));

/** "Error rate, percent" and "at most 2 percent" for one approved metric. */
export const metricName = (m: Pick<Metric, 'key' | 'unit'>) => `${m.key.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())}, ${m.unit}`;
export const metricRule = ruleText;

/** The approved metrics of one owner, from the criteria the read serves. */
export const metricsOf = (s: Pick<Stability, 'criteria'>, owner: string): Metric[] => (criteriaOf(s)?.metrics ?? []).filter((m) => m.owner === owner);

// ---- Log an observation ----
export type Reading = { value: string; unknown: boolean };
export type ObservationForm = { owner: string; observedAt: string; confirmed: '' | 'yes' | 'no' | 'unknown'; reference: string; proof: string; readings: Record<string, Reading> };
export const emptyObservation = (): ObservationForm => ({ owner: '', observedAt: '', confirmed: '', reference: '', proof: '', readings: {} });

export const hasTokens = (s: Pick<Stability, 'expected_revision' | 'case_revision'>) => typeof s.expected_revision === 'number' && typeof s.case_revision === 'number';
export const canObserve = (s: Stability) => s.criteria !== null && s.configuration_id !== null && s.observation_owners.length > 0;

/** The first thing missing, in the order the form is read; null when the form can be sent. */
export function observationHeld(s: Stability, f: ObservationForm): string | null {
  if (!hasTokens(s)) return TEXT.noVersion;
  if (f.owner === '') return 'Choose who is recording this.';
  if (isoOf(f.observedAt) === null) return 'Say when this was observed.';
  if (f.confirmed === '') return 'Say whether stability is confirmed.';
  for (const m of metricsOf(s, f.owner)) {
    const r = f.readings[m.key];
    if (!r || (!r.unknown && parseNumber(r.value) === null)) return `Enter ${metricName(m)}, or tick Not known.`;
  }
  if (f.reference.trim() === '') return 'Write a reference.';
  if (s.proofs.length === 0) return TEXT.noProof;
  if (f.proof === '') return 'Choose a proof.';
  return null;
}

/** One entry per approved key of the chosen owner: the number typed, or null for Not known. Typed 0 stays 0. */
export function observationMetrics(s: Stability, f: ObservationForm): Record<string, number | null> {
  const out: Record<string, number | null> = {};
  for (const m of metricsOf(s, f.owner)) {
    const r = f.readings[m.key];
    out[m.key] = r && !r.unknown ? parseNumber(r.value) : null;
  }
  return out;
}

/** What the person typed, as the request's own fields. The revisions and the configuration come from the descriptor. */
export function observationInputs(s: Stability, f: ObservationForm): Record<string, unknown> {
  return {
    owner: f.owner,
    observed_at: isoOf(f.observedAt),
    confirmed: f.confirmed === 'yes' ? true : f.confirmed === 'no' ? false : null,
    reference: f.reference.trim(),
    evidence_id: Number(f.proof),
    metrics: observationMetrics(s, f),
  };
}

/** True when the read shows a new observation for the owner: more rows, or this owner's row has a different source. */
export function observationAdded(before: Stability, after: Stability, owner: string): boolean {
  if (after.observations.length > before.observations.length) return true;
  const was = before.observations.find((o) => o.owner === owner)?.source_id;
  const now = after.observations.find((o) => o.owner === owner)?.source_id;
  return now !== undefined && now !== was;
}

// ---- Set the criteria ----
export type MetricRow = { key: string; unit: string; owner: string; operator: string; threshold: string };
export type CriteriaForm = { hours: string; owners: string[]; metrics: MetricRow[]; proof: string; effectiveFrom: string };
export const emptyRow = (): MetricRow => ({ key: '', unit: '', owner: '', operator: '', threshold: '' });
export const emptyCriteria = (): CriteriaForm => ({ hours: '', owners: [], metrics: [emptyRow()], proof: '', effectiveFrom: '' });

/** Messages for the typed rows that are wrong now (not for ones left empty): beside the field, as the person types. */
export function rowProblems(f: CriteriaForm): { key?: string; threshold?: string; unit?: string; owner?: string }[] {
  return f.metrics.map((m, i) => {
    const out: { key?: string; threshold?: string; unit?: string; owner?: string } = {};
    if (m.key !== '' && !KEY.test(m.key)) out.key = TEXT.keyPattern;
    else if (m.key !== '' && m.owner !== '' && f.metrics.some((o, j) => j < i && o.key === m.key && o.owner === m.owner)) out.key = TEXT.duplicate;
    if (m.unit.length > UNIT_LIMIT) out.unit = `Use at most ${UNIT_LIMIT} characters.`;
    if (m.threshold.trim() !== '' && parseNumber(m.threshold) === null) out.threshold = 'Enter a number.';
    if (m.owner !== '' && f.owners.length > 0 && !f.owners.includes(m.owner)) out.owner = 'This owner is not one of those who confirm stability.';
    return out;
  });
}

export const hoursProblem = (hours: string): string | null => {
  if (hours.trim() === '') return null;
  const n = parseNumber(hours);
  return n === null || n < 0 || n > MAX_HOURS ? `Enter a number of hours from 0 to ${MAX_HOURS}.` : null;
};

export function criteriaHeld(s: Stability, f: CriteriaForm): string | null {
  if (!hasTokens(s)) return TEXT.noVersion;
  if (parseNumber(f.hours) === null || hoursProblem(f.hours)) return 'Enter the window length in hours.';
  if (f.owners.length === 0) return 'Choose who confirms stability.';
  if (f.metrics.length === 0) return 'Add a metric.';
  const problems = rowProblems(f);
  for (const [i, m] of f.metrics.entries()) {
    if (m.key === '' || m.unit.trim() === '' || m.owner === '' || m.operator === '' || parseNumber(m.threshold) === null) return `Finish metric ${i + 1}.`;
    if (Object.keys(problems[i]).length > 0) return `Fix metric ${i + 1}.`;
  }
  if (isoOf(f.effectiveFrom) === null) return 'Say when the criteria take effect.';
  if (proofOptions(s, 'policy_decision').length === 0) return TEXT.noPolicyProof;
  if (f.proof === '') return 'Choose a policy decision.';
  return null;
}

/** The criteria as typed, with the two fixed members; no issue clearance. */
export function criteriaInputs(f: CriteriaForm): Record<string, unknown> {
  return {
    criteria: {
      clock: 'elapsed_hours_since_release',
      minimum_hours: parseNumber(f.hours),
      confirmation_owners: OWNERS.filter((o) => f.owners.includes(o)),
      metrics: f.metrics.map((m) => ({ key: m.key, unit: m.unit.trim(), owner: m.owner, operator: m.operator, threshold: parseNumber(m.threshold) })),
      financial_controls: 'independent',
    },
    evidence_id: Number(f.proof),
    effective_from: isoOf(f.effectiveFrom),
  };
}

// ---- The commands (described, not sent) ----
export function hypercareCommands(s: Stability, ctx: Pick<LineContext, 'workId'>): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/stability`;
  const noToken = hasTokens(s) ? {} : { disabledReason: TEXT.noVersion };
  const out: CommandDescriptor[] = [];
  if (canObserve(s)) {
    out.push(
      makeCommand({ id: OBSERVE_ID, label: 'Record observation', url, tokens: { expected_revision: s.expected_revision, case_revision: s.case_revision }, action: null, fixed: { configuration_id: s.configuration_id }, successStatuses: [201], ...noToken }),
    );
  }
  if (s.can_draft_criteria) {
    out.push(makeCommand({ id: CRITERIA_ID, label: 'Save the draft', url: `${url}/criteria`, tokens: { case_revision: s.case_revision }, action: null, successStatuses: [201], ...noToken }));
  }
  return out;
}

/** The review command, made from the policy read's own revision and the item's state id. */
export const reviewCommand = (caseId: string, configurationId: number, caseRevision: number, label: string): CommandDescriptor =>
  makeCommand({ id: REVIEW_ID, label, url: `/api/v1/setup/${caseId}/policy-configurations/${configurationId}/review`, tokens: { case_revision: caseRevision }, action: null, successStatuses: [200] });

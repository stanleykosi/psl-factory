// F-97: the planning panel (SCR-42), read only. Turns the department-owner requests, the project's planning packet and its source
// clarifications into Sections. Unknown effort stays apart from "not applicable" and from zero. Writes (department inputs, effort
// review, readiness, handoff, owner assignment) are not drawn here yet.
import type { ApiError } from '@/api/errors';
import type { paths } from '@/api/live-schema';
import { formatDayTime } from '@/components';
import type { StaffRecords } from '@/features/staff-records/staffRecords';
import type { Cell, Item, Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type OwnerRequests = Get<'/api/v1/work/{work_id}/planning-owner-requests'>;
export type Planning = Get<'/api/v1/projects/{case_id}/planning'>;
export type Sources = Get<'/api/v1/projects/{case_id}/planning/source-clarifications'>;
export type Schedule = NonNullable<Planning['schedule']>;
export type ReadFailed = { error: ApiError };
export type PlanningReadback = { requests: OwnerRequests; planning: Planning | ReadFailed; sources: Sources | ReadFailed; staff?: StaffRecords | null };

type Input = NonNullable<Planning['departments'][number]['input']>;

export const NOT_RECORDED = 'Not recorded';
const failed = (r: object): r is ReadFailed => 'error' in r;
const cell = (column: string, value: string | null | undefined): Cell => ({ column, text: value ?? '' });

/** Why a read the person cannot have is not drawn: no access, or a failure. */
export const unreadable = (what: string, error: ApiError) => (error.kind === 'not_found' || error.kind === 'forbidden' ? `${what} isn’t available to you here.` : `We couldn’t load ${what.toLowerCase()}.`);

const EFFORT: Record<Input['effort_state'], string> = { known: 'Estimated', unknown: 'Effort unknown', not_applicable: 'Not applicable' };
const days = (n: string) => `${n} person-days`;

/** The estimate as words: a number only when the department gave one; unknown reads empty (drawn Unknown), never 0. */
export function estimate(input: Input): string {
  if (input.effort_state === 'not_applicable') return 'Not applicable';
  return input.effort_state === 'known' && input.person_days !== null ? days(input.person_days) : '';
}

function departments(p: Planning): Section[] {
  if (p.departments.length === 0) return [{ key: 'departments', kind: 'text', title: 'Departments', items: [{ id: 'none', text: 'No department has been asked for an estimate yet.' }] }];
  const rows = p.departments.map(
    (d): Item => ({
      id: d.department,
      cells: [
        cell('department', d.department),
        d.input === null
          ? { column: 'status', tag: { label: 'Waiting for an estimate', tone: 'neutral' } }
          : { column: 'status', tag: d.input.changed_effort ? { label: 'Changed from costing', tone: 'uncertain' } : { label: EFFORT[d.input.effort_state], tone: d.input.effort_state === 'known' ? 'verified' : 'neutral' } },
        d.input === null ? { column: 'estimate', text: '' } : cell('estimate', estimate(d.input)),
        d.input === null ? { column: 'received', date: { unknown: true } } : { column: 'received', date: { date: d.input.received_at.slice(0, 10), unknown: false } },
      ],
    }),
  );
  const said = p.departments.flatMap((d): Item[] => (d.input ? [{ id: d.department, label: d.department, text: d.input.summary, detail: `From ${d.input.source_party}, received ${formatDayTime(d.input.received_at)}` }] : []));
  const out: Section[] = [
    {
      key: 'departments',
      kind: 'table',
      title: 'Departments',
      columns: [
        { key: 'department', label: 'Department', kind: 'text' },
        { key: 'status', label: 'Status', kind: 'tag' },
        { key: 'estimate', label: 'Estimate', kind: 'text' },
        { key: 'received', label: 'Received', kind: 'date' },
      ],
      items: rows,
    },
  ];
  if (said.length > 0) out.push({ key: 'said', kind: 'text', title: 'What each department said', items: said });
  if (p.departments.some((d) => d.input?.changed_effort)) {
    out.push({
      key: 'effort',
      kind: 'facts',
      title: 'Changed effort',
      items: [
        { id: 'reviewed', label: 'Reviewed against costing', ...(p.effort_reviewed ? { tag: { label: 'Reviewed', tone: 'verified' as const } } : { value: 'Not reviewed yet' }) },
        ...(p.review_roles.length > 0 ? [{ id: 'roles', label: 'Reviewed by', value: p.review_roles.join(', ') }] : []),
      ],
    });
  }
  return out;
}

function held(p: Planning, s: Sources | ReadFailed): Section[] {
  const items: Item[] = [];
  if (p.finding) items.push({ id: 'finding', text: p.finding, severity: 'medium' });
  for (const q of p.packet?.questions ?? []) if (q.state === 'unresolved') items.push({ id: `q-${q.key}`, label: q.key, text: q.detail, severity: 'medium' });
  for (const c of p.packet?.source_correlations ?? []) if (c.state !== 'current') items.push({ id: `c-${c.key}`, label: c.key, text: c.detail, detail: c.state === 'conflicting' ? 'Conflicts with another source' : 'Left out of the packet', severity: 'high' });
  if (!failed(s)) for (const f of s.findings) items.push({ id: `f-${f.key}`, label: f.key, text: f.detail, severity: 'medium' });
  return items.length === 0 ? [] : [{ key: 'held', kind: 'findings', title: 'What is holding this', items }];
}

const OWNER: Record<string, { label: string; tone: 'neutral' | 'uncertain' | 'verified' }> = {
  unassigned: { label: 'Nobody set to receive it', tone: 'uncertain' },
  assigned: { label: 'Owner set', tone: 'verified' },
  source_access_held: { label: 'Source access held', tone: 'uncertain' },
};

function clarifications(s: Sources): Section[] {
  const out: Section[] = [];
  if (s.clarifications.length > 0) {
    out.push({
      key: 'owners',
      kind: 'table',
      title: 'Who receives the department requests',
      columns: [
        { key: 'what', label: 'Request', kind: 'text' },
        { key: 'owner', label: 'Owner', kind: 'tag' },
        { key: 'status', label: 'Status', kind: 'text' },
      ],
      items: s.clarifications.map((c): Item => ({ id: c.key, cells: [cell('what', c.key), { column: 'owner', tag: OWNER[c.owner_status] ?? { label: c.owner_status, tone: 'neutral' } }, cell('status', c.status.replaceAll('_', ' '))] })),
    });
  }
  if (s.reviewed_costing) out.push({ key: 'costing', kind: 'facts', title: 'Reviewed costing', items: [{ id: 'disposition', label: 'Decision', value: s.reviewed_costing.disposition.replaceAll('_', ' ') }] });
  return out;
}

function requests(r: OwnerRequests): Section[] {
  if (r.requests.length === 0) return [];
  return [
    {
      key: 'requests',
      kind: 'text',
      title: 'Requests waiting for this department',
      items: r.requests.map((q): Item => ({ id: String(q.request_id), label: q.role, text: `${q.reference} · ${q.kind.replaceAll('_', ' ')}`, detail: `Requested ${formatDayTime(q.requested_at)} · source received ${formatDayTime(q.source_received_at)}` })),
    },
  ];
}

/** 9 Dec 2026 (Line 5): a plan drafted from the approved Costing proposal needs the PM's confirmation, not department decisions. */
function confirmation(p: Planning): Section[] {
  const c = p.plan_confirmation;
  if (!c) return [];
  return [{ key: 'plan-confirmation', kind: 'facts', title: 'Tola’s plan from Costing', items: [{ id: 'confirmed', label: 'PM confirmation', tag: c.confirmed ? { label: 'Confirmed', tone: 'verified' } : { label: 'Waiting for the PM', tone: 'neutral' } }] }];
}

function readiness(p: Planning): Section[] {
  if (!p.readiness) return [{ key: 'readiness', kind: 'facts', title: 'Readiness', items: [{ id: 'state', label: 'Readiness', value: 'Not prepared yet' }] }];
  const out: Section[] = [{ key: 'readiness', kind: 'facts', title: 'Readiness', items: [{ id: 'state', label: 'Readiness', tag: { label: 'Prepared', tone: 'verified' } }] }];
  if (p.readiness.delivery_dossiers.length > 0) out.push({ key: 'dossiers', kind: 'text', title: 'Delivery handoff', items: p.readiness.delivery_dossiers.map((d) => ({ id: String(d.id), text: d.label })) });
  return out;
}

const BASELINE_STATE = { done: { label: 'Done', tone: 'verified' }, waiting: { label: 'Waiting', tone: 'neutral' }, held: { label: 'Held', tone: 'uncertain' } } as const;

/** 9 Dec 2026 (Line 5): Tola's baseline proposal from Costing's own records, step by step, with what each rests on. */
function baseline(p: Planning): Section[] {
  const b = p.baseline;
  if (!b) return [];
  if (b.state === 'adopted') return [{ key: 'baseline', kind: 'facts', title: 'Project baseline', items: [{ id: 'adopted', label: 'Baseline', tag: { label: 'Agreed', tone: 'verified' } }] }];
  const out: Section[] = [
    {
      key: 'baseline',
      kind: 'table',
      title: 'Project baseline',
      columns: [
        { key: 'step', label: 'Step', kind: 'text' },
        { key: 'state', label: 'Status', kind: 'tag' },
        { key: 'detail', label: 'Detail', kind: 'text' },
      ],
      items: b.steps.map((step): Item => ({ id: step.key, cells: [cell('step', step.label), { column: 'state', tag: BASELINE_STATE[step.state] }, cell('detail', step.detail)] })),
    },
  ];
  if (b.sources.length > 0) {
    out.push({ key: 'baseline-why', kind: 'text', title: 'Why Tola proposes this baseline', items: b.sources.map((source): Item => ({ id: `${source.label}-${source.evidence_id}`, label: source.label, text: `Record ${source.evidence_id}` })) });
  }
  return out;
}

export function planningSections({ requests: r, planning, sources }: PlanningReadback): Section[] {
  const out: Section[] = [];
  if (failed(planning)) out.push({ key: 'unavailable', kind: 'text', title: 'Departments', items: [{ id: 'planning', text: unreadable('The planning packet', planning.error) }] });
  else out.push(...departments(planning), ...held(planning, sources), ...requests(r), ...confirmation(planning), ...baseline(planning), ...readiness(planning));
  if (failed(planning)) out.push(...requests(r));
  if (failed(sources)) out.push({ key: 'sources-unavailable', kind: 'text', items: [{ id: 'sources', text: unreadable('The list of who receives each request', sources.error) }] });
  else out.push(...clarifications(sources));
  return out;
}


// --- the plan the station boards draw (10 Dec 2026, L05) -----------------------------------------------------------------------

const DAY = 86_400_000;
/** A plain date moved by whole days, as a plain date (a week is Monday to Friday, so a milestone is due on the Friday of its last week). */
function addDays(date: string, days: number): string {
  const [y, m, d] = date.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d) + days * DAY).toISOString().slice(0, 10);
}
/** "11 Jan" or "11 Jan 2027" from a plain date. */
export function dayWords(date: string | null | undefined, year = false): string {
  if (!date) return NOT_RECORDED;
  const d = new Date(`${date}T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? date : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(year ? { year: 'numeric' } : {}), timeZone: 'UTC' });
}

export type PlanRow = {
  key: string;
  /** The milestone's name, or the billing stage's trigger when no milestone carries it (an invoice stage with no dates). */
  name: string;
  invoiceOnly: boolean;
  weeks: number | null;
  startWeek: number | null;
  endWeek: number | null;
  /** Plain dates; null while the planned start is not set. */
  starts: string | null;
  due: string | null;
  stage: { name: string; percent: string } | null;
};

export const percentWords = (percent: string) => `${Number(percent)}%`;

// --- the PM's changes to Tola's plan (10 Dec 2026, L05 board 1) -------------------------------------------------------------------

/** A phase of the plan: the Tola phase it came from (null for one the PM added), its name, its milestone, its weeks, the billing stage its milestone carries
 * (an index into the schedule's billing stages, or null) and Tola's reason. */
export type Phase = { origin: number | null; phase: string; milestone: string; weeks: number; stage: number | null; why: string };

/** Tola's own phases, split from Costing's modules and team days by role. This is what every "was" compares with. */
export const basePhases = (s: Schedule): Phase[] => s.tola_phases.map((p) => ({ ...p }));

/** The plan as it stands: the PM's latest saved version, or Tola's. */
export const currentPhases = (s: Schedule): Phase[] => (s.revision ? s.revision.phases.map((p) => ({ ...p })) : basePhases(s));

const stageWords = (s: Schedule, index: number | null) => {
  const stage = index === null ? undefined : s.billing_stages[index];
  return stage ? `${stage.name} · ${percentWords(stage.percent)}` : 'None';
};

/** The phases laid end to end from the planned start: a phase starts on the Monday after the one before it and is due on the Friday of its last week. */
export function phaseRows(s: Schedule, phases: Phase[]): PlanRow[] {
  let week = 1;
  return phases.map((p, i): PlanRow => {
    const startWeek = week;
    const endWeek = week + p.weeks - 1;
    week = endWeek + 1;
    const stage = p.stage === null ? undefined : s.billing_stages[p.stage];
    return {
      key: `phase-${i}`,
      name: p.milestone,
      invoiceOnly: false,
      weeks: p.weeks,
      startWeek,
      endWeek,
      starts: s.planned_start ? addDays(s.planned_start, (startWeek - 1) * 7) : null,
      due: s.planned_start ? addDays(s.planned_start, endWeek * 7 - 3) : null,
      stage: stage ? { name: stage.name, percent: stage.percent } : null,
    };
  });
}

/** The billing stage due at the SOW signing, drawn first and read only: it sits above phase 1 and no milestone carries it. */
export function invoiceRows(s: Schedule): PlanRow[] {
  const stage = s.initial_stage === null ? undefined : s.billing_stages[s.initial_stage];
  return stage ? [{ key: 'stage-initial', name: stage.name, invoiceOnly: true, weeks: null, startWeek: null, endWeek: null, starts: null, due: null, stage: { name: stage.name, percent: stage.percent } }] : [];
}

/** The milestone rows of the plan as it stands (the PM's version when there is one). */
export const standingRows = (s: Schedule): PlanRow[] => phaseRows(s, currentPhases(s));

/** The billing stages against the SOW for a set of phases: how many are placed, and every problem in words (none when they match). */
export function stageCheck(s: Schedule, phases: Phase[]): { placed: number; of: number; problems: string[]; matches: boolean } {
  const problems: string[] = [];
  const first = s.initial_stage;
  let placed = first === null ? 0 : 1;
  s.billing_stages.forEach((stage, i) => {
    if (i === first) return;
    const on = phases.filter((p) => p.stage === i);
    if (on.length === 0) problems.push(`“${stage.name}” is not on any milestone.`);
    else if (on.length > 1) problems.push(`“${stage.name}” is on two milestones.`);
    else placed += 1;
  });
  const total = s.billing_stages.reduce((n, b) => n + Number(b.percent), 0);
  if (s.billing_stages.length === 0) problems.push('Costing holds no billing stages for this project.');
  else if (Math.abs(total - 100) > 0.001) problems.push(`The billing stages add up to ${total}%, not 100% of the SOW.`);
  return { placed, of: s.billing_stages.length, problems, matches: problems.length === 0 };
}

/** The summary's words: "₦28,600,000 matches the SOW", or the first problem. */
export const stageSummary = (s: Schedule, check: ReturnType<typeof stageCheck>) => (check.matches ? (s.sow_total ? `${s.sow_total} matches the SOW` : 'Every stage is placed; the SOW total is not recorded') : check.problems[0]);

/** The pilot go-live is the due date of the milestone that holds the "Pilot live" stage; the full rollout is the last phase's end. */
const pilotAt = (s: Schedule, phases: Phase[]): number => phases.findIndex((p) => p.stage !== null && /pilot/i.test(s.billing_stages[p.stage]?.trigger ?? ''));

/** The dates the summary tracks, for a set of phases: how long the build is, when the pilot is live and when the rollout completes. */
export function milestoneFacts(s: Schedule, phases: Phase[]) {
  const rows = phaseRows(s, phases);
  const pilot = pilotAt(s, phases);
  return { weeks: phases.reduce((n, p) => n + p.weeks, 0), pilot: pilot >= 0 ? rows[pilot].due : null, rollout: rows.at(-1)?.due ?? null };
}

const wasOf = (p: Phase, base: Phase[]) => (p.origin === null ? undefined : base[p.origin]);

/** What differs from Tola's phase: each field's old words, only for the fields the PM changed. null when nothing differs. */
export function phaseWas(p: Phase, base: Phase[], s?: Schedule): { weeks?: number; phase?: string; milestone?: string; stage?: string } | null {
  const was = wasOf(p, base);
  if (!was) return null;
  const out = {
    ...(was.weeks !== p.weeks && { weeks: was.weeks }),
    ...(was.phase !== p.phase && { phase: was.phase }),
    ...(was.milestone !== p.milestone && { milestone: was.milestone }),
    ...(s && was.stage !== p.stage && { stage: stageWords(s, was.stage) }),
  };
  return Object.keys(out).length > 0 ? out : null;
}

/** The plain-words list of what the PM changed from Tola's plan, for the summary. */
export function changesFromTola(phases: Phase[], base: Phase[], s?: Schedule): string[] {
  const out: string[] = [];
  for (const p of phases) {
    const was = phaseWas(p, base, s);
    if (p.origin === null) out.push(`Added ${p.phase.trim() || 'a phase'}, ${p.weeks} ${p.weeks === 1 ? 'week' : 'weeks'}.`);
    else if (was) {
      const bits = [
        was.weeks !== undefined && `${p.phase} is ${p.weeks} ${p.weeks === 1 ? 'week' : 'weeks'}; Tola had ${was.weeks}`,
        was.phase !== undefined && `renamed from ${was.phase}`,
        was.milestone !== undefined && `milestone was ${was.milestone}`,
        was.stage !== undefined && s && `${p.milestone} now carries ${stageWords(s, p.stage)}; Tola had ${was.stage}`,
      ].filter(Boolean);
      out.push(`${bits.join(', ')}.`);
    }
  }
  for (const b of base) if (!phases.some((p) => p.origin === base.indexOf(b))) out.push(`Removed ${b.phase}.`);
  const kept = phases.filter((p) => p.origin !== null).map((p) => p.origin as number);
  if (kept.some((o, i) => i > 0 && o < kept[i - 1])) out.push('The order is changed.');
  return out;
}

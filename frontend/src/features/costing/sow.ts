// 5 Dec 2026: the Costing line in PSL's way of working (GET /work/{id}/sow). The panel names the path ("Answering a client
// RFP" or "Direct proposal") and shows the line's records: the scope (station 1), the estimates (people and days per role) and milestones
// (station 2), the billing split on the proposal (station 4, fixed once decisions start) and the SOW overview (station 7),
// with what the line waits for, how it closed if it did, and the SOW PDF. Presentation only: the price, every rule and who
// may act come from the read; unknown stays unknown.
import type { paths } from '@/api/live-schema';
import { formatDayTime, UNKNOWN } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type SowRead = Get<'/api/v1/work/{work_id}/sow'>;
export type ScopeRecord = NonNullable<SowRead['scope']>;
export type EstimatesRecord = NonNullable<SowRead['estimates']>;
export type Titled = ScopeRecord['modules'][number];
export type Stage = NonNullable<SowRead['split']>['billing_stages'][number];
/** 7 Dec 2026 (STATION-f-price): the costing rule's price the split is billed on. */
export type PriceLevel = NonNullable<SowRead['split']>['price_level'];
export const LEVEL_NAMES: Record<PriceLevel, string> = { standard: 'Standard', baseline: 'Baseline', floor: 'Floor' };
export type BidOutcome = NonNullable<SowRead['bid_outcome']>;
export type DraftResult = paths['/api/v1/work/{work_id}/sow/draft']['post']['responses'][200]['content']['application/json'];
export type DraftKind = DraftResult['kind'];

export const IDS = { scope: 'sow.scope', estimates: 'sow.estimates', split: 'sow.billing_split', overview: 'sow.overview', bidPrice: 'sow.bid_price', bidOutcome: 'sow.bid_outcome' } as const;
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';

// Form values: weeks, days and percentages stay as typed until sent.
export type MilestoneRow = { name: string; start_week: string; end_week: string };
// 6 Dec 2026: each row is a role, people and days each (total days = people x days each); the confirming person and time are the
// record, so a row takes no proof upload.
export type RoleRow = {
  role_key: string;
  people: string;
  days_each: string;
  reason: string;
  proposed_by: 'tola' | 'person';
};
export type ScopeForm = { design_deliverables: Titled[]; development_deliverables: Titled[]; modules: Titled[]; out_of_scope: string; source_ids: number[]; drafted_by_agent: boolean };
export type EstimatesForm = { roles: RoleRow[]; running_costs: Record<string, string>; milestones: MilestoneRow[]; milestones_drafted_by_agent: boolean };
export type OverviewForm = { brief: string; overview: string; objectives: Titled[]; source_ids: number[]; drafted_by_agent: boolean };

const lines = (text: string) =>
  text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
const week = (value: string) => (/^\d{1,2}$/.test(value.trim()) ? parseInt(value, 10) : null);
const trim = (rows: Titled[]) => rows.map((r) => ({ title: r.title.trim(), description: r.description.trim() }));
const titledHeld = (rows: Titled[]) => (rows.some((r) => !r.title.trim() || !r.description.trim()) ? 'Give every item a title and a description.' : null);

export function scopeForm(s: Omit<ScopeRecord, 'id' | 'recorded_by' | 'recorded_at'> | null): ScopeForm {
  return s
    ? { design_deliverables: s.design_deliverables, development_deliverables: s.development_deliverables, modules: s.modules, out_of_scope: s.out_of_scope.join('\n'), source_ids: s.source_ids, drafted_by_agent: s.drafted_by_agent }
    : { design_deliverables: [], development_deliverables: [], modules: [], out_of_scope: '', source_ids: [], drafted_by_agent: false };
}

export function scopeHeld(f: ScopeForm): string | null {
  if (f.design_deliverables.length + f.development_deliverables.length === 0) return 'Add at least one design or development deliverable.';
  if (f.modules.length === 0) return 'Add at least one core functional module.';
  const titled = titledHeld([...f.design_deliverables, ...f.development_deliverables, ...f.modules]);
  if (titled) return titled;
  return lines(f.out_of_scope).length === 0 ? 'List what is out of scope, one item per line.' : null;
}

export const scopeBody = (f: ScopeForm) => ({
  design_deliverables: trim(f.design_deliverables),
  development_deliverables: trim(f.development_deliverables),
  modules: trim(f.modules),
  out_of_scope: lines(f.out_of_scope),
  source_ids: f.source_ids,
  drafted_by_agent: f.drafted_by_agent,
});

const milestoneRows = (rows: { name: string; start_week: number; end_week: number }[]): MilestoneRow[] =>
  rows.map((m) => ({ name: m.name, start_week: String(m.start_week), end_week: String(m.end_week) }));

const AMOUNT = /^\d{1,15}(\.\d{1,2})?$/;
const WHOLE = /^\d{1,3}$/;
const DAYS = /^\d{1,4}(\.\d{1,3})?$/;
const ZERO = /^0+(\.0+)?$/;

/** People x days each, in thousandths of a day, or null while either is not a number yet. */
function thousandths(r: Pick<RoleRow, 'people' | 'days_each'>): number | null {
  const days = /^(\d{1,4})(?:\.(\d{1,3}))?$/.exec(r.days_each.trim());
  if (!WHOLE.test(r.people.trim()) || !days) return null;
  return parseInt(r.people, 10) * (parseInt(days[1], 10) * 1000 + parseInt((days[2] ?? '').padEnd(3, '0'), 10));
}

/** "40", "31" or "12.5": the total days of a row, or null while it cannot be worked out. */
export function totalDays(r: Pick<RoleRow, 'people' | 'days_each'>): string | null {
  const t = thousandths(r);
  if (t === null) return null;
  const whole = Math.floor(t / 1000);
  const rest = String(t % 1000).padStart(3, '0').replace(/0+$/, '');
  return rest ? `${whole}.${rest}` : String(whole);
}

/** A card of daily rates has no working days a month: the planning hint assumes a 5-day week, as the Estimates board says (PSL to confirm). */
export const ASSUMED_WEEK_DAYS = 5;

/** Working days in a week for the hint: a quarter of the card's working days a month, or the assumed 5 on a card of daily rates; null when unknown. */
export function weekDays(workingDays: number | null, unit: 'day' | 'month' | null = 'month'): number | null {
  if (workingDays) return Math.round((workingDays / 4) * 10) / 10;
  return unit === 'day' ? ASSUMED_WEEK_DAYS : null;
}

/** A planning hint, not a rule: the longest role's days each in whole weeks (see `weekDays`). */
export function indicativeWeeks(rows: Pick<RoleRow, 'people' | 'days_each'>[], workingDays: number | null, unit: 'day' | 'month' | null = 'month'): number | null {
  const longest = Math.max(0, ...rows.map((r) => (DAYS.test(r.days_each.trim()) ? parseFloat(r.days_each) : 0)));
  if (longest <= 0) return null;
  if (workingDays) return Math.ceil((longest * 4) / workingDays - 1e-9);
  return unit === 'day' ? Math.ceil(longest / ASSUMED_WEEK_DAYS - 1e-9) : null;
}

export function estimatesForm(e: EstimatesRecord | null, keys: string[]): EstimatesForm {
  return {
    roles: e
      ? e.roles.map((r) => ({
          role_key: r.role_key,
          people: String(r.people),
          days_each: r.days_each,
          reason: r.reason,
          proposed_by: r.proposed_by,
        }))
      : [],
    // unknown is never zero: a running cost the PM has not entered stays empty and blocks the confirmation
    running_costs: Object.fromEntries(keys.map((k) => [k, e?.running_costs[k as keyof EstimatesRecord['running_costs']] ?? ''])),
    milestones: e ? milestoneRows(e.milestones) : [],
    milestones_drafted_by_agent: e?.milestones_drafted_by_agent ?? false,
  };
}

/** Tola's proposal as the form: her rows and the running costs she could justify (the rest stay empty). Milestones are kept. */
export function withEstimateDraft(
  f: EstimatesForm,
  draft: { roles: { role_key: string; people: number; days_each: string; reason: string }[]; running_costs: Record<string, string> },
): EstimatesForm {
  return {
    ...f,
    roles: draft.roles.map((r) => ({ ...NEW_ROLE, role_key: r.role_key, people: String(r.people), days_each: r.days_each, reason: r.reason, proposed_by: 'tola' })),
    running_costs: Object.fromEntries(Object.keys(f.running_costs).map((k) => [k, draft.running_costs[k] || ''])),
  };
}

export const NEW_ROLE: RoleRow = { role_key: '', people: '1', days_each: '', reason: '', proposed_by: 'person' };

export const withMilestones = (f: EstimatesForm, rows: { name: string; start_week: number; end_week: number }[]): EstimatesForm => ({ ...f, milestones: milestoneRows(rows), milestones_drafted_by_agent: true });

export function estimatesHeld(f: EstimatesForm, labels: Record<string, string> = {}): string | null {
  if (f.roles.length === 0) return 'Add the people and days for at least one role.';
  for (const r of f.roles) {
    if (!r.role_key) return 'Choose the role for every estimate.';
    if (!WHOLE.test(r.people.trim()) || parseInt(r.people, 10) < 1) return 'Enter the number of people as a whole number from 1.';
    if (!DAYS.test(r.days_each.trim()) || ZERO.test(r.days_each.trim())) return 'Enter the days each as a number above 0, such as 20 or 12.5.';
  }
  if (new Set(f.roles.map((r) => r.role_key)).size !== f.roles.length) return 'Enter each role once.';
  for (const [key, v] of Object.entries(f.running_costs)) {
    if (!v.trim()) return `${labels[key] ?? 'A running cost'}: enter 0 if there is none.`;
    if (!AMOUNT.test(v.trim())) return 'Enter each running cost as an amount such as 0 or 250000.';
  }
  for (const m of f.milestones) {
    const start = week(m.start_week);
    const end = week(m.end_week);
    if (!m.name.trim() || start === null || end === null || start < 1 || end < start || end > 52) return 'Give every milestone a name, a start week and an end week (1 to 52).';
  }
  return null;
}

export const estimatesBody = (f: EstimatesForm) => ({
  roles: f.roles.map((r) => ({
    role_key: r.role_key,
    people: parseInt(r.people, 10),
    days_each: r.days_each.trim(),
    reason: r.reason.trim(),
    proposed_by: r.proposed_by,
  })),
  running_costs: Object.fromEntries(Object.entries(f.running_costs).map(([k, v]) => [k, v.trim()])),
  milestones: f.milestones.map((m) => ({ name: m.name.trim(), start_week: week(m.start_week) ?? 0, end_week: week(m.end_week) ?? 0 })),
  milestones_drafted_by_agent: f.milestones_drafted_by_agent,
});

/** "30" → 3000, "12.5" → 1250: a percentage in hundredths, or null when it is not one. */
export function hundredths(value: string): number | null {
  const match = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!match) return null;
  return parseInt(match[1], 10) * 100 + parseInt((match[2] ?? '').padEnd(2, '0'), 10);
}

/** "Adds up to 100%" or "Adds up to 90% (must be 100%)", or null when a percentage is not a number yet. */
export function stagesTotal(stages: Stage[]): { text: string; exact: boolean } | null {
  let total = 0;
  for (const stage of stages) {
    const part = hundredths(stage.percent);
    if (part === null) return null;
    total += part;
  }
  const text = `${Math.floor(total / 100)}${total % 100 ? `.${String(total % 100).padStart(2, '0').replace(/0$/, '')}` : ''}%`;
  return { text: total === 10000 ? `Adds up to ${text}` : `Adds up to ${text} (must be 100%)`, exact: total === 10000 };
}

export function splitHeld(stages: Stage[], milestones: string[] = []): string | null {
  if (stages.length === 0) return 'Add the billing stages.';
  if (stages.some((s) => !s.name.trim() || !s.trigger.trim())) return 'Give every billing stage a name and when it is billed.';
  const picked = stages.map((s) => s.name.trim()).filter((name) => milestones.includes(name));
  if (new Set(picked).size !== picked.length) return 'Bill each milestone once.';
  const total = stagesTotal(stages);
  if (!total) return 'Enter each billing percentage as a number such as 30 or 12.5.';
  return total.exact ? null : `${total.text}.`;
}

export const splitBody = (stages: Stage[], level: PriceLevel = 'standard') => ({
  billing_stages: stages.map((s) => ({ name: s.name.trim(), percent: s.percent.trim(), trigger: s.trigger.trim() })),
  price_level: level,
});

export function overviewForm(o: OverviewForm | null): OverviewForm {
  return o ? { brief: o.brief, overview: o.overview, objectives: o.objectives, source_ids: o.source_ids, drafted_by_agent: o.drafted_by_agent } : { brief: '', overview: '', objectives: [], source_ids: [], drafted_by_agent: false };
}

export function overviewHeld(f: OverviewForm): string | null {
  if (!f.brief.trim()) return 'Write the one-line brief for the cover.';
  if (!f.overview.trim()) return 'Write the project overview.';
  if (f.objectives.length === 0) return 'Add at least one project objective.';
  return titledHeld(f.objectives);
}

export const overviewBody = (f: OverviewForm) => ({ brief: f.brief.trim(), overview: f.overview.trim(), objectives: trim(f.objectives), source_ids: f.source_ids, drafted_by_agent: f.drafted_by_agent });

const fact = (id: string, label: string, value: string) => ({ id, label, value });

export function sowSections(d: SowRead): Section[] {
  const weeks = d.estimates && d.estimates.milestones.length > 0 ? `${Math.max(...d.estimates.milestones.map((m) => m.end_week))} weeks` : 'Not entered';
  const items = [
    fact('path', 'Path', d.path_label),
    fact('scope', 'Scope', d.scope ? `${d.scope.design_deliverables.length + d.scope.development_deliverables.length} deliverables · ${d.scope.modules.length} modules · ${d.scope.out_of_scope.length} out of scope` : 'Not confirmed'),
    fact('estimates', 'Estimates', d.estimates ? `${d.estimates.roles.length} roles${d.estimates.for_current_scope ? '' : ' (for an earlier scope)'}` : 'Not confirmed'),
    fact('weeks', 'Duration', weeks),
    fact('total', 'Total cost', d.total ?? UNKNOWN),
    fact('split', 'Billing split', d.split ? d.split.billing_stages.map((s) => `${s.percent}% ${s.name}`).join(' · ') : 'Not proposed'),
  ];
  const text = [
    ...(d.waiting ? [{ id: 'waiting', text: d.waiting }] : []),
    ...(d.bid
      ? [
          {
            id: 'bid',
            text: d.bid.differs
              ? `The price changed after the bid response was sent: ${d.bid.sent} sent, ${d.bid.approved ?? 'no approved price'} now. The new price needs its approvals and a revised bid response.`
              : `Bid response sent with the approved price, ${d.bid.sent}.`,
          },
        ]
      : []),
    ...(d.closure ? [{ id: 'closure', text: `${d.closure.kind === 'bid_lost' ? 'The bid was lost' : 'The client declined the proposal'} · ${formatDayTime(d.closure.at)}: ${d.closure.reason}` }] : []),
    ...(d.psl_layout === false ? [{ id: 'layout', text: 'This line’s commercial inputs use another SOW template, so these stations and PSL’s layout do not apply.' }] : []),
    ...(d.split_locked && d.split ? [{ id: 'locked', text: 'Decisions have started: the billing split is fixed for this proposal.' }] : []),
    ...(d.overview ? [{ id: 'overview', text: `SOW overview saved by ${d.overview.recorded_by} · ${formatDayTime(d.overview.recorded_at)}${d.overview.drafted_by_agent ? ' (drafted by Tola, checked by the PM).' : '.'}` }] : []),
    ...d.blockers.map((b, n) => ({ id: `blocker-${n}`, text: b })),
  ];
  return [
    { key: 'sow', kind: 'facts', title: `Scope, estimates and SOW (PSL layout)${d.proposal_number ? ` · proposal ${d.proposal_number}` : ''}`, items },
    ...(text.length > 0 ? [{ key: 'sow-state', kind: 'text', items: text }] : []),
  ] as Section[];
}

export function sowCommands(d: SowRead, ctx: { workId: number }): CommandDescriptor[] {
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const url = `/api/v1/work/${ctx.workId}/sow`;
  // 7 Dec 2026 (STATION-f-bidoutcome): the client's decision, for whoever the read says may record it (not only the PM)
  const outcome = d.bid_outcome?.can_record ? [makeCommand({ id: IDS.bidOutcome, label: 'Record outcome', url, tokens, fixed: {}, successStatuses: [201] })] : [];
  if (!d.can_record) return outcome;
  const make = (id: string, label: string, fixed: Record<string, unknown>) => makeCommand({ id, label, url, tokens, keyField: 'operation_key', fixed, successStatuses: [201] });
  const out = [make(IDS.scope, 'Save the scope', { predecessor_id: d.scope?.id ?? null })];
  if (d.can_prepare_bid_price) {
    out.push(makeCommand({ id: IDS.bidPrice, label: 'Prepare the bid price from the approved proposal', url, tokens, fixed: {}, successStatuses: [201] }));
  }
  if (d.scope) out.push(make(IDS.estimates, 'Confirm the estimate', { predecessor_id: d.estimates?.id ?? null }));
  if (d.proposal_id !== null && d.proposal_reason === null) {
    if (!d.split_locked) out.push(make(IDS.split, 'Save the billing split', { proposal_id: d.proposal_id, predecessor_id: d.split?.id ?? null }));
    out.push(make(IDS.overview, d.overview ? 'Save changes to the overview' : 'Save the SOW overview', { proposal_id: d.proposal_id, predecessor_id: d.overview?.id ?? null }));
  }
  return [...out, ...outcome].map((c) => (tokens.expected_revision == null || tokens.case_revision == null ? { ...c, disabledReason: NO_TOKEN } : c));
}

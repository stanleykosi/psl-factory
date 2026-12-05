// 5 Dec 2026: the Costing line in PSL's way of working (GET /work/{id}/sow). The panel names the path ("Answering a client
// RFP" or "Direct proposal") and shows the line's records: the scope (station 1), the team leads' estimates and milestones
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
export type DraftResult = paths['/api/v1/work/{work_id}/sow/draft']['post']['responses'][200]['content']['application/json'];
export type DraftKind = DraftResult['kind'];

export const IDS = { scope: 'sow.scope', estimates: 'sow.estimates', split: 'sow.billing_split', overview: 'sow.overview', bidPrice: 'sow.bid_price' } as const;
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';

// Form values: weeks, days and percentages stay as typed until sent.
export type MilestoneRow = { name: string; start_week: string; end_week: string };
export type RoleRow = { role_key: string; days: string; proof: 'upload' | 'team' | 'kept'; upload_id: number | null; team_input: string; source_party: string; kept_evidence_id: number | null };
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

export function estimatesForm(e: EstimatesRecord | null, keys: string[]): EstimatesForm {
  return {
    roles: e
      ? e.roles.map((r) => ({ role_key: r.role_key, days: r.days, proof: 'kept', upload_id: null, team_input: '', source_party: r.source_party, kept_evidence_id: r.proof_evidence_id }))
      : [],
    running_costs: Object.fromEntries(keys.map((k) => [k, e?.running_costs[k as keyof EstimatesRecord['running_costs']] ?? '0'])),
    milestones: e ? milestoneRows(e.milestones) : [],
    milestones_drafted_by_agent: e?.milestones_drafted_by_agent ?? false,
  };
}

export const withMilestones = (f: EstimatesForm, rows: { name: string; start_week: number; end_week: number }[]): EstimatesForm => ({ ...f, milestones: milestoneRows(rows), milestones_drafted_by_agent: true });

export function estimatesHeld(f: EstimatesForm): string | null {
  if (f.roles.length === 0) return 'Add the days for at least one role.';
  for (const r of f.roles) {
    if (!r.role_key) return 'Choose the role for every estimate.';
    if (!/^\d{1,4}(\.\d{1,3})?$/.test(r.days.trim()) || /^0+(\.0+)?$/.test(r.days.trim())) return 'Enter the days as a number above 0, such as 20 or 12.5.';
    if (r.proof === 'upload' && (r.upload_id === null || !r.source_party.trim())) return 'Attach the team lead’s estimate and say who gave it.';
    if (r.proof === 'team' && !r.team_input) return 'Choose the bid’s recorded team input.';
  }
  if (new Set(f.roles.map((r) => r.role_key)).size !== f.roles.length) return 'Enter each role once.';
  if (Object.values(f.running_costs).some((v) => !/^\d{1,15}(\.\d{1,2})?$/.test(v.trim()))) return 'Enter each running cost as an amount such as 0 or 250000.';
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
    days: r.days.trim(),
    proof_evidence_id: r.proof === 'kept' ? r.kept_evidence_id : null,
    proof_upload_id: r.proof === 'upload' ? r.upload_id : null,
    rfp_contribution_id: r.proof === 'team' ? parseInt(r.team_input, 10) : null,
    source_party: r.proof === 'team' ? null : r.source_party.trim(),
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

export function splitHeld(stages: Stage[]): string | null {
  if (stages.length === 0) return 'Add the billing stages.';
  if (stages.some((s) => !s.name.trim() || !s.trigger.trim())) return 'Give every billing stage a name and when it is billed.';
  const total = stagesTotal(stages);
  if (!total) return 'Enter each billing percentage as a number such as 30 or 12.5.';
  return total.exact ? null : `${total.text}.`;
}

export const splitBody = (stages: Stage[]) => ({ billing_stages: stages.map((s) => ({ name: s.name.trim(), percent: s.percent.trim(), trigger: s.trigger.trim() })) });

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
    fact('estimates', 'Estimates', d.estimates ? `${d.estimates.roles.length} roles${d.estimates.for_current_scope ? '' : ' (for an earlier scope)'}` : 'Not recorded'),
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
  if (!d.can_record) return [];
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const url = `/api/v1/work/${ctx.workId}/sow`;
  const make = (id: string, label: string, fixed: Record<string, unknown>) => makeCommand({ id, label, url, tokens, keyField: 'operation_key', fixed, successStatuses: [201] });
  const out = [make(IDS.scope, 'Save the scope', { predecessor_id: d.scope?.id ?? null })];
  if (d.can_prepare_bid_price) {
    out.push(makeCommand({ id: IDS.bidPrice, label: 'Prepare the bid price from the approved proposal', url, tokens, fixed: {}, successStatuses: [201] }));
  }
  if (d.scope) out.push(make(IDS.estimates, 'Save the estimates', { predecessor_id: d.estimates?.id ?? null }));
  if (d.proposal_id !== null && d.proposal_reason === null) {
    if (!d.split_locked) out.push(make(IDS.split, 'Save the billing split', { proposal_id: d.proposal_id, predecessor_id: d.split?.id ?? null }));
    out.push(make(IDS.overview, 'Save the SOW overview', { proposal_id: d.proposal_id, predecessor_id: d.overview?.id ?? null }));
  }
  return out.map((c) => (tokens.expected_revision == null || tokens.case_revision == null ? { ...c, disabledReason: NO_TOKEN } : c));
}

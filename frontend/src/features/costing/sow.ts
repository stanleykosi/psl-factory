// 5 Dec 2026: the client SOW in PSL's own Scope of Work layout on the costing work (GET /work/{id}/sow). The PM enters the
// SOW details on the current proposal: billing stages (adding up to 100%, fixed once approvals start), milestones by week,
// what is out of scope and the narrative Tola drafts from the won bid. The panel says what still stops the SOW and links its
// PDF. Presentation only: the price, every rule and who may act come from the read; unknown stays unknown.
import type { paths } from '@/api/live-schema';
import { formatDayTime, UNKNOWN } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type SowRead = Get<'/api/v1/work/{work_id}/sow'>;
export type SowInputs = NonNullable<SowRead['inputs']>;
export type Titled = SowInputs['objectives'][number];
export type Milestone = SowInputs['milestones'][number];
export type Stage = SowInputs['billing_stages'][number];
export type SowDraft = paths['/api/v1/work/{work_id}/sow/draft']['post']['responses'][200]['content']['application/json'];

export const IDS = { save: 'sow.save' } as const;
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';

/** The form's values: what the save sends, with weeks and percentages still as typed. */
export type SowForm = {
  brief: string;
  overview: string;
  objectives: Titled[];
  design_deliverables: Titled[];
  development_deliverables: Titled[];
  modules: Titled[];
  milestones: { name: string; start_week: string; end_week: string }[];
  billing_stages: Stage[];
  out_of_scope: string;
  source_ids: number[];
  drafted_by_agent: boolean;
};

export const EMPTY_FORM: SowForm = {
  brief: '',
  overview: '',
  objectives: [],
  design_deliverables: [],
  development_deliverables: [],
  modules: [],
  milestones: [],
  billing_stages: [],
  out_of_scope: '',
  source_ids: [],
  drafted_by_agent: false,
};

type Filled = Omit<SowInputs, 'id' | 'recorded_by' | 'recorded_at'> | SowDraft['draft'];

/** The form from saved details or Tola's draft; a draft keeps the stages already typed (Tola never proposes money). */
export function formFrom(value: Filled, stages: Stage[] = []): SowForm {
  return {
    brief: value.brief,
    overview: value.overview,
    objectives: value.objectives,
    design_deliverables: value.design_deliverables,
    development_deliverables: value.development_deliverables,
    modules: value.modules,
    milestones: value.milestones.map((m) => ({ name: m.name, start_week: String(m.start_week), end_week: String(m.end_week) })),
    billing_stages: value.billing_stages.length > 0 ? value.billing_stages : stages,
    out_of_scope: value.out_of_scope.join('\n'),
    source_ids: value.source_ids,
    drafted_by_agent: value.drafted_by_agent,
  };
}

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

const week = (value: string) => (/^\d{1,2}$/.test(value.trim()) ? parseInt(value, 10) : null);

/** Why the details cannot be saved yet, in words, or null. The server checks everything again. */
export function formHeld(form: SowForm): string | null {
  if (!form.brief.trim()) return 'Write the one-line brief for the cover.';
  if (!form.overview.trim()) return 'Write the project overview.';
  if (form.objectives.length === 0) return 'Add at least one project objective.';
  if (form.design_deliverables.length + form.development_deliverables.length === 0) return 'Add at least one design or development deliverable.';
  if (form.modules.length === 0) return 'Add at least one core functional module.';
  const lists = [...form.objectives, ...form.design_deliverables, ...form.development_deliverables, ...form.modules];
  if (lists.some((row) => !row.title.trim() || !row.description.trim())) return 'Give every item a title and a description.';
  if (form.milestones.length === 0) return 'Add at least one milestone.';
  for (const m of form.milestones) {
    const start = week(m.start_week);
    const end = week(m.end_week);
    if (!m.name.trim() || start === null || end === null || start < 1 || end < start || end > 52) return 'Give every milestone a name, a start week and an end week (1 to 52).';
  }
  if (form.billing_stages.length === 0) return 'Add the billing stages.';
  if (form.billing_stages.some((s) => !s.name.trim() || !s.trigger.trim())) return 'Give every billing stage a name and when it is billed.';
  const total = stagesTotal(form.billing_stages);
  if (!total) return 'Enter each billing percentage as a number such as 30 or 12.5.';
  if (!total.exact) return `${total.text}.`;
  if (outOfScope(form).length === 0) return 'List what is out of scope, one item per line.';
  return null;
}

export const outOfScope = (form: SowForm) =>
  form.out_of_scope
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

/** The save body's fields. */
export function payload(form: SowForm) {
  const trim = (rows: Titled[]) => rows.map((r) => ({ title: r.title.trim(), description: r.description.trim() }));
  return {
    brief: form.brief.trim(),
    overview: form.overview.trim(),
    objectives: trim(form.objectives),
    design_deliverables: trim(form.design_deliverables),
    development_deliverables: trim(form.development_deliverables),
    modules: trim(form.modules),
    milestones: form.milestones.map((m) => ({ name: m.name.trim(), start_week: week(m.start_week) ?? 0, end_week: week(m.end_week) ?? 0 })),
    billing_stages: form.billing_stages.map((s) => ({ name: s.name.trim(), percent: s.percent.trim(), trigger: s.trigger.trim() })),
    out_of_scope: outOfScope(form),
    source_ids: form.source_ids,
    drafted_by_agent: form.drafted_by_agent,
  };
}

const fact = (id: string, label: string, value: string) => ({ id, label, value });

export function sowSections(d: SowRead): Section[] {
  if (d.proposal_id === null) {
    return [{ key: 'sow', kind: 'text', title: 'Scope of Work (PSL layout)', items: [{ id: 'none', text: 'No proposal is ready yet.' }] }];
  }
  const i = d.inputs;
  const items = [
    fact('total', 'Total cost', d.total ?? UNKNOWN),
    fact('stages', 'Billing structure', i ? i.billing_stages.map((s) => `${s.percent}% ${s.name}`).join(' · ') : 'Not entered'),
    fact('weeks', 'Duration', i && i.milestones.length > 0 ? `${Math.max(...i.milestones.map((m) => m.end_week))} weeks` : 'Not entered'),
    fact('milestones', 'Milestones', i ? String(i.milestones.length) : 'Not entered'),
    fact('scope', 'Out of scope', i ? `${i.out_of_scope.length} items` : 'Not entered'),
  ];
  const text = [
    i
      ? { id: 'by', text: `Entered by ${i.recorded_by} · ${formatDayTime(i.recorded_at)}${i.drafted_by_agent ? '. The narrative was drafted by Tola and checked by the PM.' : '.'}` }
      : { id: 'by', text: 'The SOW details are not entered yet.' },
    ...(d.psl_layout === false ? [{ id: 'layout', text: 'This work’s commercial inputs use another SOW template, so the SOW will not use PSL’s layout.' }] : []),
    ...(d.stages_locked ? [{ id: 'locked', text: 'Approvals have started: the billing stages are fixed for this proposal.' }] : []),
    ...d.blockers.map((b, n) => ({ id: `blocker-${n}`, text: b })),
  ];
  return [
    { key: 'sow', kind: 'facts', title: `Scope of Work (PSL layout)${d.proposal_number ? ` · proposal ${d.proposal_number}` : ''}`, items },
    { key: 'sow-state', kind: 'text', items: text },
  ] as Section[];
}

export function sowCommands(d: SowRead, ctx: { workId: number }): CommandDescriptor[] {
  if (!d.can_record || d.proposal_id === null) return [];
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const command = makeCommand({
    id: IDS.save,
    label: 'Save the SOW details',
    url: `/api/v1/work/${ctx.workId}/sow`,
    tokens,
    keyField: 'operation_key',
    action: null,
    fixed: { proposal_id: d.proposal_id, predecessor_id: d.inputs?.id ?? null },
    successStatuses: [201],
  });
  return [tokens.expected_revision == null || tokens.case_revision == null ? { ...command, disabledReason: NO_TOKEN } : command];
}

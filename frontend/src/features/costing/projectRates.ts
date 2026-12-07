// 4 Dec 2026: a different rate for one role on the costing work's project (GET /work/{id}/project-rates). The PM asks for a
// monthly rate for a role with the reason and proof; the project's Head of PMO (or the CEO when the Head of PMO asked)
// approves or returns it; every costing calculated after approval uses it. Presentation only: the rates, who decides and
// who may act come from the read.
import type { paths } from '@/api/live-schema';
import { formatAmount, formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type RatesRead = Get<'/api/v1/work/{work_id}/project-rates'>;
export type RoleRate = RatesRead['roles'][number];
export type Waiting = NonNullable<RoleRate['waiting']>;

export const NOTE_LIMIT = 4000;
export const IDS = { request: 'project-rates.request', approve: 'project-rates.approve', ret: 'project-rates.return', withdraw: 'project-rates.withdraw' } as const;
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';
const VERDICT_WORDS: Record<string, string> = { approve: 'approved', return: 'returned', withdraw: 'withdrawn' };

/** "a day" on a card of daily rates (7 Dec 2026, `rate_unit`), "a month" on a monthly card. */
export const unitWord = (d: Pick<RatesRead, 'rate_unit'>) => (d.rate_unit === 'day' ? 'day' : 'month');

export function rateSections(d: RatesRead): Section[] {
  const perMonth = (value: string) => `${formatAmount(value)} a ${unitWord(d)}`;
  if (!d.rates_visible) {
    return [{ key: 'rates', kind: 'text', title: 'Rates on this project', items: [{ id: 'restricted', text: 'Shown to people who can read the costing.' }] }];
  }
  if (d.roles.length === 0) {
    return [{ key: 'rates', kind: 'text', title: 'Rates on this project', items: [{ id: 'none', text: d.note ?? d.request_reason ?? 'No rate card is in use on this project yet.' }] }];
  }
  const items = d.roles.map((r) => ({
    id: r.key,
    label: r.name,
    value: r.differs ? `${perMonth(r.project_monthly)} on this project (card: ${formatAmount(r.card_monthly)})` : `${perMonth(r.card_monthly)} (card rate)`,
  }));
  const text = d.roles.flatMap((r) => {
    const out: { id: string; text: string }[] = [];
    if (r.in_force && r.differs) out.push({ id: `${r.key}-force`, text: `${r.name}: ${perMonth(r.in_force.monthly_rate)} asked by ${r.in_force.asked_by}, approved by ${r.in_force.approved_by} · ${formatDayTime(r.in_force.approved_at)}. ${r.in_force.reason}` });
    if (r.waiting) out.push({ id: `${r.key}-wait`, text: `${r.name}: ${perMonth(r.waiting.monthly_rate)} asked by ${r.waiting.asked_by} · ${formatDayTime(r.waiting.asked_at)}. Waiting for ${r.waiting.decider.replace(/^The/, 'the')}. ${r.waiting.reason}` });
    return out;
  });
  const history = d.history.filter((h) => h.verdict !== 'approve').slice(0, 5).map((h) => ({ id: `h-${h.id}`, text: `${h.role} at ${perMonth(h.monthly_rate)}: ${VERDICT_WORDS[h.verdict]} by ${h.by} · ${formatDayTime(h.at)}. ${h.note}` }));
  const sections: Section[] = [{ key: 'rates', kind: 'facts', title: `Rates on this project${d.working_days && unitWord(d) === 'month' ? ` · ${d.working_days} working days a month` : ''}`, items }];
  const notes = [...text, ...history];
  if (notes.length > 0 || d.fixed) {
    sections.push({ key: 'rates-record', kind: 'text', items: notes.length > 0 ? notes : [{ id: 'fixed', text: 'The statement of work is signed, so the project’s rates are fixed.' }] } as Section);
  }
  return sections;
}

export function rateCommands(d: RatesRead, ctx: { workId: number }): CommandDescriptor[] {
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const url = `/api/v1/work/${ctx.workId}/project-rates`;
  const out: CommandDescriptor[] = [];
  if (d.can_request) {
    out.push(makeCommand({ id: IDS.request, label: 'Ask for a different rate', url, tokens, keyField: 'operation_key', successStatuses: [201] }));
  }
  const decide = d.roles.some((r) => r.waiting?.can_decide);
  const withdraw = d.roles.some((r) => r.waiting?.can_withdraw);
  if (decide) {
    out.push(makeCommand({ id: IDS.approve, label: 'Approve the rate', url, tokens, successStatuses: [201] }));
    out.push(makeCommand({ id: IDS.ret, label: 'Return it', url, tokens, successStatuses: [201] }));
  }
  if (withdraw) out.push(makeCommand({ id: IDS.withdraw, label: 'Withdraw', url, tokens, successStatuses: [201] }));
  return out.map((c) => (tokens.expected_revision == null || tokens.case_revision == null ? { ...c, disabledReason: NO_TOKEN } : c));
}

/** Why the request cannot be sent yet, in words, or null. */
export function requestHeld(e: { role: string | undefined; monthly: string; reason: string; uploadId: number | null; current?: string; unit?: 'day' | 'month' | null }): string | null {
  if (!e.role) return 'Choose the role.';
  const raw = e.monthly.replace(/,/g, '').trim();
  const [word, example] = e.unit === 'day' ? ['daily', '125000'] : ['monthly', '2500000'];
  if (raw === '') return `Enter the ${word} rate.`;
  if (!/^\d{1,18}(\.\d{1,2})?$/.test(raw) || Number(raw) <= 0) return `Enter a ${word} rate such as ${example}.`;
  if (e.current !== undefined && Number(raw) === Number(e.current)) return 'That is already the rate on this project.';
  if (e.reason.trim() === '') return 'Say why this project needs a different rate.';
  if (e.reason.length > NOTE_LIMIT) return `Use ${NOTE_LIMIT} characters or fewer.`;
  if (e.uploadId === null) return 'Attach the proof, for example the quote.';
  return null;
}

export function noteHeld(note: string): string | null {
  if (note.trim() === '') return 'Write a note first.';
  return note.length > NOTE_LIMIT ? `Use ${NOTE_LIMIT} characters or fewer in the note.` : null;
}

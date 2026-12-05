// 4 Dec 2026: the discount agreed with the client on the costing work's proposal (GET /work/{id}/proposal-discount). The PM
// records a percentage or an amount with a reason and the client's request; the panel shows the price before and after, the
// cost, the margin over cost and its health in PSL's words (the price judged against the calculation's baseline and floor prices). Below the floor, the CEO's own approval of the below-floor discount is a
// separate step. Presentation only: every figure, label, hold and who may act comes from the read; unknown stays unknown.
import type { paths } from '@/api/live-schema';
import { formatAmount, formatDayTime, UNKNOWN } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type DiscountRead = Get<'/api/v1/work/{work_id}/proposal-discount'>;
export type Figures = NonNullable<DiscountRead['standard']>;
export type Kind = 'percent' | 'amount';
export type Label = Figures['label'];

export const REASON_LIMIT = 4000;
export const IDS = { record: 'proposal-discount.record', approve: 'proposal-discount.approve_below_floor' } as const;
const NO_TOKEN = 'We don’t have this item’s current version yet. Reload and try again.';

/** PSL's health words for a margin. */
export const LABEL_WORDS: Record<Label, string> = {
  healthy: 'Healthy',
  below_baseline: 'Below baseline',
  below_floor: 'Below floor',
  unknown: 'Unknown',
};

/** "8.00%", or "Unknown" when the margin is not known (never 0). */
export const percentText = (value: string | null | undefined) => (value === null || value === undefined || value === '' ? UNKNOWN : `${value}%`);

/** "10.00" → "10", "12.50" → "12.5": a band as the rate card says it. */
const bandText = (value: string) => value.replace(/\.?0+$/, '');

/** "8.00% over cost; PSL’s floor is 10% over cost", or "Unknown". */
export function overCostText(f: Pick<Figures, 'margin_percent' | 'bands'>): string {
  if (f.margin_percent === null) return UNKNOWN;
  return `${f.margin_percent}% over cost${f.bands ? `; PSL’s floor is ${bandText(f.bands.floor)}% over cost` : ''}`;
}

/** "10% off" or "₦623,700.00 off". */
export const discountText = (kind: string, value: string) => (kind === 'percent' ? `${value}% off` : `${formatAmount(value)} off`);

/** "8.00% over cost · Below floor", "Unknown". */
export function healthText(f: Pick<Figures, 'margin_percent' | 'label'>): string {
  if (f.margin_percent === null) return LABEL_WORDS[f.label] ?? UNKNOWN;
  return `${percentText(f.margin_percent)} over cost · ${LABEL_WORDS[f.label] ?? f.label}`;
}

const fact = (id: string, label: string, value: string) => ({ id, label, value });

function priceFacts(standard: Figures | null, after: Figures | null) {
  if (!standard && !after) return [];
  const base = after ?? standard!;
  const items = [fact('before', 'Price before the discount', formatAmount(base.price_before))];
  if (after) {
    items.push(fact('off', 'Discount', formatAmount(after.discount_amount)), fact('after', 'Price after the discount', formatAmount(after.price_after)));
  }
  // 5 Dec 2026: the cost breakdown, internal to PSL (the client document states the price only). A calculation from a rule
  // version without contingency has no breakdown; it is never shown as a contingency of 0.
  const b = base.breakdown;
  if (b) {
    items.push(
      fact('resources', 'Resource cost', formatAmount(b.resource_cost)),
      fact('operational', 'Operational and third-party costs', formatAmount(b.operational_cost)),
      fact('contingency', `Contingency (${percentText(b.contingency_percent)} of ${b.contingency_base === 'resource_cost' ? 'resource cost' : 'resource and operational costs'})`, formatAmount(b.contingency)),
    );
  } else {
    items.push(fact('contingency', 'Contingency', 'Not part of this costing rule version'));
  }
  items.push(
    fact('cost', 'Total cost (unchanged)', formatAmount(base.project_cost)),
    fact('margin', 'Margin', healthText(base)),
    fact('baseline', 'Baseline price', formatAmount(base.price_baseline)),
    fact('floor', 'Floor price', formatAmount(base.price_floor)),
  );
  if (base.bands) items.push(fact('bands', 'PSL’s margins', `Baseline ${bandText(base.bands.baseline)}% · floor ${bandText(base.bands.floor)}% over cost`));
  return items;
}

function belowFloorLine(d: DiscountRead): string | null {
  const b = d.below_floor;
  if (b.status === 'approved') return `CEO approval of the below-floor discount: approved by ${b.by ?? 'someone'}${b.at ? ` · ${formatDayTime(b.at)}` : ''}`;
  if (b.status === 'waiting') return b.can_approve ? 'CEO approval of the below-floor discount: waiting for your approval' : 'CEO approval of the below-floor discount: waiting for the CEO';
  if (b.status === 'unknown') return 'The margin is not known, so the below-floor check cannot pass.';
  return null;
}

export function discountSections(d: DiscountRead): Section[] {
  if (d.proposal_id === null) {
    return [{ key: 'discount', kind: 'text', title: 'Discount agreed with client', items: [{ id: 'none', text: 'No proposal is ready yet.' }] }];
  }
  const discount = d.discount;
  const after = discount?.figures ?? null;
  const items = d.figures_visible ? priceFacts(d.standard, after) : [fact('restricted', 'Prices and margin', 'Shown to people who can read the costing')];
  const text = [
    discount
      ? { id: 'agreed', text: `${discountText(discount.kind, discount.value)}, recorded by ${discount.recorded_by} · ${formatDayTime(discount.recorded_at)}. ${discount.reason}` }
      : { id: 'agreed', text: 'No discount recorded: the proposal is at the standard price.' },
    ...(discount && discount.files.length > 0 ? [{ id: 'proof', text: `Client’s request: ${discount.files.map((f) => f.name).join(', ')}` }] : []),
    ...(belowFloorLine(d) ? [{ id: 'ceo', text: belowFloorLine(d)! }] : []),
  ];
  return [
    { key: 'discount', kind: 'facts', title: `Discount agreed with client${d.proposal_number ? ` · proposal ${d.proposal_number}` : ''}`, items },
    { key: 'discount-record', kind: 'text', items: text, ...(d.hold ? { note: d.hold } : {}) },
  ] as Section[];
}

export function discountCommands(d: DiscountRead, ctx: { workId: number }): CommandDescriptor[] {
  const tokens = { expected_revision: d.expected_revision, case_revision: d.case_revision };
  const url = `/api/v1/work/${ctx.workId}/proposal-discount`;
  const out: CommandDescriptor[] = [];
  if (d.can_record && d.proposal_id !== null) {
    out.push(
      makeCommand({
        id: IDS.record,
        label: d.discount ? 'Change the discount' : 'Record the discount',
        url,
        tokens,
        keyField: 'operation_key',
        fixed: { proposal_id: d.proposal_id, predecessor_id: d.discount?.id ?? null },
        successStatuses: [201],
      }),
    );
  }
  if (d.below_floor.can_approve && d.discount) {
    out.push(makeCommand({ id: IDS.approve, label: 'Approve the below-floor discount', url, tokens, fixed: { discount_id: d.discount.id }, successStatuses: [201] }));
  }
  return out.map((c) => (tokens.expected_revision == null || tokens.case_revision == null ? { ...c, disabledReason: NO_TOKEN } : c));
}

/** "10", "2.5", "623700.00": a positive decimal with at most four places (two for an amount). */
export function valueProblem(kind: Kind | undefined, value: string): string | null {
  if (!kind) return 'Choose a percentage or an amount.';
  const raw = value.replace(/,/g, '').trim();
  if (raw === '') return kind === 'percent' ? 'Enter the percentage.' : 'Enter the amount.';
  const pattern = kind === 'percent' ? /^\d{1,3}(\.\d{1,4})?$/ : /^\d{1,18}(\.\d{1,2})?$/;
  if (!pattern.test(raw) || Number(raw) <= 0) return kind === 'percent' ? 'Enter a percentage such as 10 or 2.5.' : 'Enter an amount such as 623700.00.';
  if (kind === 'percent' && Number(raw) >= 100) return 'Enter a percentage below 100.';
  return null;
}

/** Why the discount cannot be sent yet, in words, or null. */
export function recordHeld(entries: { kind: Kind | undefined; value: string; reason: string; uploadId: number | null }): string | null {
  const problem = valueProblem(entries.kind, entries.value);
  if (problem) return problem;
  if (entries.reason.trim() === '') return 'Write the reason the client gave.';
  if (entries.reason.length > REASON_LIMIT) return `Use ${REASON_LIMIT} characters or fewer in the reason.`;
  if (entries.uploadId === null) return 'Attach the client’s request.';
  return null;
}

export function noteHeld(note: string): string | null {
  if (note.trim() === '') return 'Write a note first.';
  return note.length > REASON_LIMIT ? `Use ${REASON_LIMIT} characters or fewer in the note.` : null;
}

// F-104: the ledger source panel (SCR-58 part 1). The words, the sections drawn from the read, and the form rules. The read is the
// only source: a part the API does not serve (station track, Chidi's steps, who captured or observed, lineage, treatment name,
// completeness, any amount) is not drawn. An unknown value reads "Not recorded", never 0 and never a blank.
import type { LedgerReviewBody, LedgerVerificationBody, LiveIncumbentReference } from '@/api/types';
import { formatDate, formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

export type Readback = LiveIncumbentReference;
export type State = NonNullable<Readback['observation']>['state'];
export type Verdict = Readback['review_options'][number];

export const IDS = { observe: 'ledger.observe', review: 'ledger.review', confirmMonth: 'ledger.confirm_month' } as const;
/** The contract's own literal for the review body: the type fails to build if the contract renames it. */
const REVIEW_ACTION: LedgerReviewBody['action'] = 'review';
export const REASON_LIMIT = 2000;
export const PROOF_ACCEPT = ['.png', '.pdf'];
export const NOT_RECORDED = 'Not recorded';

export const TEXT = {
  noLineage: 'This source has no lineage yet.',
  noCheck: 'There is no observation to review yet.',
  noEvidence: 'No evidence is available for this review yet.',
  needChoice: 'Choose what you found.',
  needProof: 'Add a PNG or PDF proof.',
  needEvidence: 'Choose the evidence this decision rests on.',
  needReason: 'Write a reason.',
  note: 'Recording what you saw isn’t an approval.',
  holdIndependent: 'Someone who didn’t capture or observe this source has to review it.',
  uncertain: 'We couldn’t confirm that this was recorded. Check the page before trying again.',
  recorded: 'Observation recorded.',
  decided: 'Your decision was recorded.',
  proofLink: 'Proof attached',
  proofWhy: 'QuickBooks couldn’t be read, so attach a screenshot or PDF of the record.',
} as const;

/** The four answers, in the order the form offers them. */
export const STATE_WORDS: Record<State, string> = { found: 'Found', not_found: 'Not found', unknown: 'Unknown', multiple: 'More than one' };
export const STATES = Object.keys(STATE_WORDS) as State[];
const OUTCOME_WORDS = { reported_posted: 'Reported as posted', uncertain: 'Uncertain' } as const;
export const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve reference', reject: 'Reject' };

const word = <K extends string>(words: Record<K, string>, key: string): string => (Object.hasOwn(words, key) ? words[key as K] : NOT_RECORDED);

/** "ledger_review" -> "Ledger review": light capitalisation of a value the API gives as a code. */
export function plain(value: string): string {
  const spaced = value.replace(/_/g, ' ').trim();
  return spaced === '' ? '' : spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** An evidence row's label: its kind in words and its version. */
export function evidenceLabel(row: { id?: number; kind: string; version: number; reference?: string | null; at?: string }): string {
  // 20 Dec 2026 (P26): an owner decision reads as the reference written on it and the day it was recorded, not its version number.
  if (row.reference && row.at) return `${row.reference} · ${formatDate(row.at)}`;
  const kind = row.kind === 'quickbooks_verification' ? 'QuickBooks verification' : row.kind === 'policy_decision' ? 'Owner decision' : plain(row.kind);
  return `${kind} · version ${row.version}`;
}

const known = (value: string | null | undefined): string => (typeof value === 'string' && value.trim() !== '' ? value : NOT_RECORDED);
/** Whose postings the reading covers. Only Finance posts in PSL's QuickBooks (design engineer, 18 Dec 2026), so Setup stores one fixed
 * reference meaning every posting in the company (apps/finance/month_books.ALL_POSTINGS); it reads as words, never as the raw reference. */
export const ALL_POSTINGS = 'quickbooks-company-all';
export const postedBy = (value: string | null | undefined): string => (value === ALL_POSTINGS ? 'All postings in PSL’s QuickBooks' : known(value));
const fact = (id: string, label: string, value: string): Item => ({ id, label, value });
const said = (id: string, value: string): Item[] => (value.trim() === '' ? [] : [{ id, text: value }]);

/** The line under "Review": who decided, what they said, when. A reason that is null draws no quote. */
export function decisionLine(decision: NonNullable<Readback['latest_decision']>): string {
  const who = known(decision.reviewer);
  if (decision.verdict === 'approve') return `${who} approved it`;
  return decision.reason ? `${who} rejected it: “${decision.reason}”` : `${who} rejected it`;
}

/** The hold: the stable code as plain words; a code the page does not know is drawn as it came. */
export const holdLine = (code: string): string => (code === 'independent_reviewer_required' ? TEXT.holdIndependent : code);

/** `false` is NO; anything else, including a missing or malformed value, is "Not recorded". */
const noWord = (value: unknown): string => (value === false ? 'No' : NOT_RECORDED);

export function ledgerSections(r: Readback): Section[] {
  const out: Section[] = [];
  const where = [...said('finding', r.finding), ...said('stage', plain(r.stage) === '' ? '' : `Stage: ${plain(r.stage)}`)];
  if (where.length > 0) out.push({ key: 'where', kind: 'text', title: 'Where we are', items: where });
  const s = r.source;
  out.push({
    key: 'source',
    kind: 'facts',
    title: 'The source',
    items: [
      fact('provider', 'Provider', s.provider === 'quickbooks' ? 'QuickBooks' : NOT_RECORDED),
      fact('reference', 'Reference', known(s.source_reference)),
      fact('realm', 'Realm', known(s.realm)),
      fact('entity', 'Entity', known(s.entity)),
      fact('date', 'Transaction date', s.transaction_date ? formatDate(s.transaction_date) : NOT_RECORDED),
      fact('period', 'Accounting period', known(s.accounting_period)),
      fact('user', 'Posted by', postedBy(s.incumbent_user_reference)),
      fact('target', 'Target reference', known(s.target_reference)),
      fact('outcome', 'Outcome', word(OUTCOME_WORDS, s.outcome)),
    ],
  });
  const o = r.observation;
  if (o) {
    out.push({
      key: 'observed',
      kind: 'facts',
      title: 'What was observed',
      items: [
        fact('state', 'Result', word(STATE_WORDS, o.state)),
        fact('at', 'Observed', o.observed_at ? formatDayTime(o.observed_at) : NOT_RECORDED),
        fact('target', 'Target reference', known(o.target_reference)),
        fact('version', 'Version', known(o.incumbent_version)),
      ],
    });
  }
  const d = r.latest_decision;
  if (d) out.push({ key: 'review', kind: 'text', title: 'Review', items: [{ id: 'decision', text: decisionLine(d) }, ...said('when', d.at ? formatDayTime(d.at) : '')] });
  if (r.review_hold_code) out.push({ key: 'hold', kind: 'text', title: 'Review', items: [{ id: 'hold', text: holdLine(r.review_hold_code) }] });
  const v = r.verified;
  if (v) {
    const approved = d?.verdict === 'approve' ? ` · ${formatDayTime(d.at)}` : '';
    out.push({
      key: 'verified',
      kind: 'facts',
      title: 'Verified',
      items: [fact('posting', 'Posting performed', noWord(v.posting_performed)), fact('authentic', 'Authenticity certified', noWord(v.native_authenticity_verified)), fact('recorded', 'Reference recorded', `Yes${approved}`)],
    });
  }
  return out;
}

// ---- the observe form ----

export type ObserveForm = { state: State | ''; file: File | null };
export const emptyObserve = (): ObserveForm => ({ state: '', file: null });

/** Why "Record observation" is off, or null. */
export function observeHeld(r: Readback, form: ObserveForm): string | null {
  if (r.lineage_id === null) return TEXT.noLineage;
  if (form.state === '') return TEXT.needChoice;
  if (form.file === null && r.proof_required) return TEXT.needProof;
  return null;
}

/** Step 1's body: every source field is copied from the read; the person typed none of them. `incumbent_version` is not known here. */
export function evidenceBody(r: Readback, state: State, now: Date): LedgerVerificationBody {
  const s = r.source;
  return {
    kind: 'quickbooks_verification',
    case_revision: r.case_revision,
    value: {
      provider: 'quickbooks',
      realm: s.realm,
      entity: s.entity,
      source_reference: s.source_reference,
      target_reference: s.target_reference,
      state,
      observed_at: now.toISOString(),
      transaction_date: s.transaction_date,
      accounting_period: s.accounting_period,
      treatment_evidence_id: s.treatment_evidence_id,
      incumbent_version: null,
    },
  };
}

// ---- the review form ----

export type ReviewForm = { evidence: string; reason: string };
export const emptyReview = (): ReviewForm => ({ evidence: '', reason: '' });

export function reviewHeld(r: Readback, form: ReviewForm): string | null {
  if (r.check_id === null) return TEXT.noCheck;
  if (r.review_evidence.length === 0) return TEXT.noEvidence;
  if (form.evidence === '') return TEXT.needEvidence;
  if (form.reason.trim() === '') return TEXT.needReason;
  if (form.reason.length > REASON_LIMIT) return `Use ${REASON_LIMIT} characters or fewer.`;
  return null;
}

// ---- the commands ----

/** The two writes, described from the read. Tokens are the read's own, never the work item's and never defaulted. */
export function ledgerCommands(r: Readback, ctx: { workId: number }): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/incumbent-reference`;
  const tokens = { expected_revision: r.expected_revision, case_revision: r.case_revision };
  const out: CommandDescriptor[] = [];
  if (r.can_observe && r.month_reading) {
    // Chidi read the whole month from QuickBooks: the one write confirms that reading, so no answer or proof file is sent.
    out.push(
      makeCommand({
        id: IDS.confirmMonth,
        label: 'Confirm the books',
        url,
        tokens,
        successStatuses: [201],
        disabledReason: r.lineage_id === null ? TEXT.noLineage : undefined,
      }),
    );
  } else if (r.can_observe) {
    out.push(
      makeCommand({
        id: IDS.observe,
        label: 'Record observation',
        url: `${url}/observations`,
        tokens,
        action: null,
        contentType: 'multipart/form-data',
        successStatuses: [201],
        disabledReason: r.lineage_id === null ? TEXT.noLineage : undefined,
      }),
    );
  }
  if (r.review_options.length > 0) {
    out.push(
      makeCommand({
        id: IDS.review,
        label: 'Review',
        url,
        tokens,
        action: REVIEW_ACTION,
        successStatuses: [201],
        disabledReason: r.check_id === null ? TEXT.noCheck : undefined,
      }),
    );
  }
  return out;
}

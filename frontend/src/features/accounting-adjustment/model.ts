// F-101B: the accounting adjustment page's words, pure. Amounts are the strings the server sent, shown as given: no currency (the
// read has none), no sum, no comparison. Review state is the read's verdict, never derived.
import type { ApiError } from '@/api/errors';
import type { LiveAdjustment } from '@/api/types';

export const TEXT = {
  unavailable: 'This record is unavailable.',
  forbidden: 'You can’t view this adjustment.',
  shortly: 'Try again shortly.',
  unreachable: 'We couldn’t reach the server.',
  noLines: 'No lines.',
  notReviewed: 'Not reviewed yet',
} as const;

const VERDICT = { approve: 'Approved', return: 'Returned', reject: 'Rejected' } as const;
const KIND = { additive: 'Additive', reclassification: 'Reclassification' } as const;

export type AdjustmentModel = { reference: string; version: string; kind: string; lines: { account: string; amount: string }[]; evidence: string; review: string };

export function adjustmentModel(a: LiveAdjustment): AdjustmentModel {
  return {
    reference: a.reference,
    version: `Version ${a.version}`,
    kind: KIND[a.kind] ?? a.kind,
    lines: a.lines.map((l) => ({ account: l.account, amount: l.amount })),
    evidence: `Based on evidence ${a.evidence_id}`,
    review: a.review_verdict ? VERDICT[a.review_verdict] : TEXT.notReviewed,
  };
}

/** What a failed read says; 401 is the signed-out state and is not worded here. */
export function failureText(error: ApiError): string | null {
  switch (error.kind) {
    case 'unauthenticated':
      return null;
    case 'not_found':
      return TEXT.unavailable;
    case 'forbidden':
      return TEXT.forbidden;
    case 'rate_limited':
    case 'read_limited':
      return TEXT.shortly;
    case 'network':
      return TEXT.unreachable;
    default:
      return error.status === 503 ? TEXT.shortly : 'We couldn’t load this page. Try again shortly.';
  }
}

/** Only a failure a retry can change offers Try again. */
export const canRetry = (error: ApiError) => error.kind === 'rate_limited' || error.kind === 'read_limited' || error.kind === 'network' || error.status === 503 || error.kind === 'server';

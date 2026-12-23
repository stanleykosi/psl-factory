import { positiveId } from '@/api/validate';
import type { operations } from '@/api/live-schema';

export type MappingReview = operations['finance_reports_hub_confirm']['requestBody']['content']['application/json'];

// Copy only immutable review tokens, never a live reference to a polled record.
export function mappingReview(value?: Partial<MappingReview> | null): MappingReview | null {
  if (!value) return null;
  const { mapping_id, source_version, review_fingerprint } = value;
  return positiveId(mapping_id) && positiveId(source_version) && typeof review_fingerprint === 'string' && /^[a-f0-9]{64}$/.test(review_fingerprint)
    ? { mapping_id, source_version, review_fingerprint } : null;
}

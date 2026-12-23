// F-102B: the fixed asset writes without a page: which forms the read offers, the bodies they make, and what is refused before any
// request. The reads are the live-shaped mock's own answers (mock/assets-reviews-live.mjs).
import { describe, expect, it } from 'vitest';

import type { LiveAssets } from '@/api/types';
import { assetsCommands, canCapture, captureHeld, captureInputs, datesHeld, datesInputs, emptyDates, emptyOpening, IDS, openingHeld, proofRefusal, REFERENCE, reviewForms, reviewHeld, reviewInputs, TEXT, unclearAssetIds } from '@/features/fixed-assets/assetsModel';

// @ts-expect-error plain ESM module without type declarations
import { assetsWritesLive } from '../mock/assets-reviews-live.mjs';

const read = (id: number) => {
  const [, body] = assetsWritesLive({ method: 'get', url: new URL(`http://mock/api/v1/work/${id}/assets`), scenario: undefined, csrfOk: true, persona: 'finance_lead' }) as [number, LiveAssets];
  return structuredClone(body);
};
const ctx = { workId: 8303, caseId: '00000000-0000-4000-8000-000000008303', revision: 4, caseRevision: 9 };
const pdf = { type: 'application/pdf', size: 1000 };

describe('the forms the read offers', () => {
  it('draws one form per listed option with only its verdicts, and none when the list is empty', () => {
    expect(reviewForms(read(8301))).toEqual([]);
    const [register] = reviewForms(read(8303));
    expect(register.heading).toBe('Review the asset register');
    expect(register.verdicts.map((v) => v.verdict)).toEqual(['approve', 'return', 'reject']);
    expect(register.verdicts.map((v) => v.label)).toEqual(['Approve register', 'Return with a note', 'Reject']);
  });
  it('maps the basis purpose to the dates review and revoke to Withdraw approval only where listed', () => {
    expect(reviewForms(read(8304)).map((f) => f.heading)).toEqual(['Review the dates']);
    const all = reviewForms(read(8306));
    expect(all.map((f) => f.heading)).toEqual(['Review the asset register', 'Review the dates', 'Review the schedule']);
    expect(all.map((f) => f.verdicts.some((v) => v.label === 'Withdraw approval'))).toEqual([false, false, true]);
  });
  it('draws no option the page does not know', () => {
    const a = read(8303);
    a.review_options = [{ target_id: 9, purpose: 'payroll' as never, verdicts: ['approve'] }];
    expect(reviewForms(a)).toEqual([]);
  });
});

describe('the review body', () => {
  it('asset variant carries the purpose; the schedule variant carries none', () => {
    const [register] = reviewForms(read(8303));
    expect(reviewInputs(register.option, 'approve', '801', '')).toEqual({ kind: 'asset', purpose: 'register', target_id: 501, verdict: 'approve', evidence_id: 801, note: '' });
    const schedule = reviewForms(read(8305))[0];
    const body = reviewInputs(schedule.option, 'revoke', '802', 'because');
    expect(body).toEqual({ kind: 'asset', purpose: 'schedule', target_id: 504, verdict: 'revoke', evidence_id: 802, note: 'because' });
    expect('purpose' in body).toBe(false);
  });
  it('needs evidence for every verdict and a note for return, reject and revoke only', () => {
    expect(reviewHeld('approve', 0, '', '')).toBe(TEXT.noEvidence);
    expect(reviewHeld('approve', 2, '', '')).toBe(TEXT.chooseEvidence);
    expect(reviewHeld('approve', 2, '801', '')).toBeNull();
    for (const v of ['return', 'reject', 'revoke'] as const) {
      expect(reviewHeld(v, 2, '801', '  ')).toBe(TEXT.needNote);
      expect(reviewHeld(v, 2, '801', 'why')).toBeNull();
    }
  });
});

describe('capture, dates and the corrected proof', () => {
  it('checks the reference with the server pattern and sends no case id', () => {
    for (const bad of ['', '-x', '.x', ' x', 'a b', 'a'.repeat(101), 'a/b']) expect(REFERENCE.test(bad)).toBe(false);
    for (const good of ['R-1', 'a', 'REG_2025.v1:final', 'a'.repeat(100)]) expect(REFERENCE.test(good)).toBe(true);
    expect(captureHeld(2, '801', '-x')).toBe(TEXT.referenceBad);
    expect(captureHeld(0, '', 'R-1')).toBe(TEXT.noEvidence);
    expect(captureHeld(2, '', 'R-1')).toBe(TEXT.chooseEvidence);
    expect(captureInputs('801', 'R-1')).toEqual({ reference: 'R-1', evidence_id: 801 });
  });
  it('offers capture only for an empty register with evidence', () => {
    expect(canCapture(read(8302))).toBe(true);
    expect(canCapture(read(8301))).toBe(false);
    expect(canCapture({ ...read(8302), review_evidence: [] })).toBe(false);
  });
  it('refuses a proof that is not a PDF or is over the limit, before sending', () => {
    expect(proofRefusal(null)).toBe(TEXT.noFile);
    expect(proofRefusal({ type: 'image/png', size: 10 })).toBe(TEXT.notPdf);
    expect(proofRefusal({ type: '', size: 10 })).toBe(TEXT.notPdf);
    expect(proofRefusal({ type: 'application/pdf', size: 10 * 1024 * 1024 + 1 })).toBe(TEXT.tooBig);
    expect(proofRefusal(pdf)).toBeNull();
  });
  it('the dates form leaves out an empty date and names only an asset the read lists as unclear', () => {
    expect(unclearAssetIds(read(8304))).toEqual(['FA-001', 'FA-002', 'FA-003']);
    const file = new File(['%PDF'], 'p.pdf', { type: 'application/pdf' });
    const f = { ...emptyDates(), assetId: 'FA-001', service: '2025-03-01', basis: 'reviewed_in_service_date', evidenceId: '802', file };
    expect(datesHeld(2, f)).toBeNull();
    expect(datesInputs(f)).toEqual({ evidence_id: 802, asset_id: 'FA-001', in_service_date: '2025-03-01', fraction_basis: 'reviewed_in_service_date', file });
    expect(datesHeld(2, { ...f, delivery: '01/03/2025' })).toBe(TEXT.badDate);
    expect(datesHeld(2, { ...f, file: new File(['x'], 'p.png', { type: 'image/png' }) })).toBe(TEXT.notPdf);
  });
  it('the corrected proof needs a reason and a PDF', () => {
    expect(openingHeld(emptyOpening())).toBe(TEXT.needReason);
    expect(openingHeld({ reason: 'why', file: null })).toBe(TEXT.noFile);
    expect(openingHeld({ reason: 'why', file: new File(['%PDF'], 'p.pdf', { type: 'application/pdf' }) })).toBeNull();
  });
});

describe('the commands', () => {
  const ids = (a: LiveAssets) => assetsCommands(a, ctx).map((c) => c.id);
  it('describes only what the read offers', () => {
    expect(ids(read(8301))).toEqual([]);
    expect(ids(read(8303))).toEqual([IDS.review]);
    expect(ids(read(8302))).toEqual([IDS.capture]);
    expect(ids(read(8304))).toEqual([IDS.review, IDS.dates]);
    expect(ids(read(8307))).toEqual([IDS.opening]);
  });
  it('puts the revisions from the read in the body and the opening ids from opening_return, not from the form', () => {
    const [review] = assetsCommands(read(8303), ctx);
    expect(review.url).toBe('/api/v1/work/8303/reviews');
    expect(review.body({ kind: 'asset', target_id: 501, expected_revision: 99 })).toMatchObject({ expected_revision: 4, case_revision: 9 });
    const [opening] = assetsCommands(read(8307), { ...ctx, workId: 8307 });
    expect(opening.contentType).toBe('multipart/form-data');
    expect(opening.body({ reason: 'r', target_id: 1, review_id: 2 })).toMatchObject({ target_id: 502, review_id: 77, expected_revision: 4, case_revision: 9 });
    const [dates] = assetsCommands(read(8304), ctx).slice(1);
    expect(dates.url).toBe('/api/v1/projects/00000000-0000-4000-8000-000000008303/asset-registers/31/dates');
  });
  it('holds a control whose version is unknown', () => {
    const a = { ...read(8303), expected_revision: null as never, case_revision: null as never };
    expect(assetsCommands(a, { ...ctx, revision: null, caseRevision: null })[0].disabledReason).toBe(TEXT.noVersion);
  });
});

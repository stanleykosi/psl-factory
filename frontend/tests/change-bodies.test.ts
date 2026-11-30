// F-112B: the pure parts of the follow-through writes: what the read says about a document or job, why a press is held, and each body.
import { describe, expect, it } from 'vitest';

import {
  blankSignature,
  cancelOffered,
  closeHeld,
  closeInputs,
  deliveryWords,
  executionHeld,
  executionInputs,
  jobHeld,
  jobInputs,
  receiptChoices,
  restartHeld,
  restartInputs,
  reviewHeld,
  reviewInputs,
  signedAtIso,
  type CloseChoice,
} from '@/features/change-request/changeBodies';
import { followSections } from '@/features/change-request/followSections';
import type { Change } from '@/features/change-request/changeModel';

import { start } from './change-fixture';

const c = (id: number): Change => start(id);
const signed = (proof = '7903') => ({ ...blankSignature(), evidence: proof, source_system: 'DocuSign', source_reference: 'ENV-1', decision_id: 'D-1', decision_version: '1', signer_reference: 'pm', signed_at: '2026-11-22T14:30' });
const full = (): CloseChoice => ({ mode: 'signed', receipt: '502', pm: signed(), client: signed('7902'), note: 'ok' });

describe('documents and jobs', () => {
  it('Delivered only with a receipt', () => {
    expect(deliveryWords(c(7701).documents[0])).toBe('Not delivered yet');
    expect(deliveryWords(c(7702).documents[0])).toBe('Delivered');
  });
  it('Cancel is offered for any status that is not clearly over, case-insensitively', () => {
    for (const status of ['queued', 'failed', 'running', 'something new']) expect(cancelOffered({ id: 1, status, can_retry: false })).toBe(true);
    for (const status of ['delivered', 'Cancelled', ' COMPLETE ']) expect(cancelOffered({ id: 1, status, can_retry: false })).toBe(false);
  });
  it('the receipts are the union, the go-live note first, without repeats', () => {
    expect(receiptChoices(c(7708))).toEqual([502, 501]);
    expect(receiptChoices(c(7701))).toEqual([]);
  });
});

describe('document_review', () => {
  it('needs a listed verdict and a note; the body has the document id', () => {
    const ch = c(7701);
    expect(reviewHeld(ch, { versionId: 8101, verdict: 'approve', note: '' })).not.toBeNull();
    expect(reviewHeld(ch, { versionId: 8101, verdict: 'approve', note: '   ' })).not.toBeNull();
    expect(reviewHeld(ch, { versionId: 8101, verdict: 'approve', note: 'x'.repeat(4001) })).not.toBeNull();
    expect(reviewHeld(ch, { versionId: 8101, verdict: 'approve', note: 'ok' })).toBeNull();
    expect(reviewHeld(c(7702), { versionId: 8102, verdict: 'approve', note: 'ok' })).not.toBeNull();
    expect(reviewHeld(ch, { versionId: 1, verdict: 'approve', note: 'ok' })).not.toBeNull();
    expect(reviewInputs({ versionId: 8101, verdict: 'return', note: ' ok ' })).toEqual({ version_id: 8101, verdict: 'return', note: 'ok' });
  });
});

describe('execution', () => {
  const ok = { kind: 'implemented', evidence: '7901', note: 'done', scope: '' };
  it('holds without a kind, a note, a listed proof, or outside the execution stage', () => {
    const ch = c(7704);
    expect(executionHeld(ch, ok)).toBeNull();
    expect(executionHeld(ch, { ...ok, kind: undefined })).not.toBeNull();
    expect(executionHeld(ch, { ...ok, kind: 'other' })).not.toBeNull();
    expect(executionHeld(ch, { ...ok, note: ' ' })).not.toBeNull();
    expect(executionHeld(ch, { ...ok, evidence: '5' })).not.toBeNull();
    expect(executionHeld(ch, { ...ok, evidence: undefined })).not.toBeNull();
    expect(executionHeld(c(7705), ok)).toBe('No proof file is recorded for this case yet');
    expect(executionHeld(c(7701), ok)).not.toBeNull();
    expect(executionHeld(ch, { ...ok, scope: 'x'.repeat(241) })).not.toBeNull();
  });
  it('blank scope is null, items are trimmed, dossier and candidate are null', () => {
    expect(executionInputs(ok)).toEqual({ kind: 'implemented', evidence: 7901, note: 'done', scope_items: null, dossier_id: null, candidate_id: null });
    expect(executionInputs({ ...ok, scope: ' a \n\n b' }).scope_items).toEqual(['a', 'b']);
  });
});

describe('close', () => {
  const ch = c(7708);
  it('a complete signed close is allowed; each missing field holds it', () => {
    expect(closeHeld(ch, full())).toBeNull();
    for (const key of ['source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference', 'signed_at', 'evidence'] as const) {
      expect(closeHeld(ch, { ...full(), pm: { ...full().pm, [key]: key === 'evidence' ? undefined : '' } })).not.toBeNull();
      expect(closeHeld(ch, { ...full(), client: { ...full().client, [key]: key === 'evidence' ? undefined : ' ' } })).not.toBeNull();
    }
    expect(closeHeld(ch, { ...full(), mode: undefined })).not.toBeNull();
    expect(closeHeld(ch, { ...full(), receipt: undefined })).not.toBeNull();
    expect(closeHeld(ch, { ...full(), receipt: '999' })).not.toBeNull();
    expect(closeHeld(ch, { ...full(), note: '' })).not.toBeNull();
    expect(closeHeld(c(7709), full())).not.toBeNull();
    expect(closeHeld(c(7710), full())).not.toBeNull();
  });
  it('owner applicability needs no client fields and sends both null', () => {
    const f: CloseChoice = { ...full(), mode: 'owner_applicability', client: blankSignature() };
    expect(closeHeld(ch, f)).toBeNull();
    expect(closeInputs(f)).toMatchObject({ client_signature_id: null, client_signature: null, mode: 'owner_applicability' });
  });
  it('signed sends both objects with an ISO time with an offset, and never an operation_key (the command adds it)', () => {
    const body = closeInputs(full());
    expect(body.client_signature_id).toBe(7902);
    expect((body.pm_signature as { signed_at: string }).signed_at).toMatch(/^2026-11-22T14:30:00[+-]\d{2}:\d{2}$/);
    expect(body).not.toHaveProperty('operation_key');
  });
  it('signedAtIso refuses anything that is not a date and time', () => {
    for (const bad of ['', '2026-11-22', '2026-13-45T10:00', 'nope', '2026-11-22T10:00:00Z']) expect(signedAtIso(bad)).toBeNull();
  });
});

describe('operate_delivery and restart', () => {
  it('retry only when can_retry, cancel only when not over, a reason always', () => {
    const ch = c(7703);
    const job = ch.jobs[0];
    expect(jobHeld(ch, { job, operation: 'retry', reason: 'r' })).toBeNull();
    expect(jobHeld(ch, { job, operation: 'retry', reason: '' })).not.toBeNull();
    expect(jobHeld(c(7701), { job: c(7701).jobs[0], operation: 'retry', reason: 'r' })).not.toBeNull();
    expect(jobHeld(c(7702), { job: c(7702).jobs[0], operation: 'cancel', reason: 'r' })).not.toBeNull();
    expect(jobInputs({ job, operation: 'cancel', reason: ' r ' })).toEqual({ job_id: 9103, operation: 'cancel', reason: 'r' });
  });
  it('restart needs can_restart and a reason of 1 to 2000', () => {
    expect(restartHeld(c(7710), 'why')).toBeNull();
    expect(restartHeld(c(7710), '')).not.toBeNull();
    expect(restartHeld(c(7710), 'x'.repeat(2001))).not.toBeNull();
    expect(restartHeld(c(7711), 'why')).not.toBeNull();
    expect(restartInputs(' why ')).toEqual({ reason: 'why' });
  });
});

describe('sections', () => {
  it('never say a notice was delivered without a receipt, and never say deployment is authorised', () => {
    const text = (id: number) => JSON.stringify(followSections({ change: c(id), register: null }));
    expect(text(7701)).not.toMatch(/Delivered|Published|authoris/);
    expect(text(7702)).toMatch(/Delivered/);
    expect(c(7701).deployment_authorized).toBe(false);
  });
  it('a stage before the notice or outside the eight codes has no follow-through sections', () => {
    expect(followSections({ change: c(4901), register: null })).toEqual([]);
    expect(followSections({ change: c(4910), register: null })).toEqual([]);
  });
});

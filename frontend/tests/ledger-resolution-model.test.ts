// F-104B: the model of the duplicate resolution: lineage row, packet filtering, predecessor, retired subset, the form's rules, the
// bodies, and the re-check and restart commands (tokens from the readback, only the reason as input, Restart only with a state).
import { describe, expect, it } from 'vitest';

import type { LiveIncumbentReference } from '@/api/types';
import { resolutionCommands } from '@/features/ledger-source-resolution/LedgerResolutionActions';
import { emptyPropose, lineageRow, packetsFor, predecessorFor, proposeBody, proposeHeld, referenceChoices, stateLine, tickedClaims, verdictsFor, type Packet, type Resolutions } from '@/features/ledger-source-resolution/resolutionModel';

const CASE = '00000000-0000-4000-8000-000000009101';
const claim = (id: number, source: string, target: string | null) => ({ id, case_id: CASE, source_reference: source, target_reference: target });
const packet = (patch: Partial<Packet> = {}): Packet => ({ id: 5, reference: 'JE-7741', mode: 'duplicate_alias', version: 1, selected_id: 11, current_reviewed: false, members: [{ lineage_id: 11, disposition: 'selected' }, { lineage_id: 12, disposition: 'retired' }], last_review_id: null, last_verdict: null, ...patch });
const data = (resolutions: Packet[] = []): Resolutions => ({ case_revision: 9, claims: [claim(11, 'JE-7741', 'JE-7741-A'), claim(12, 'JE-7741', null), claim(13, 'JE-8820', null)], resolutions, resolution_evidence: [] });
const full = { ...emptyPropose(), ticked: [11, 12], keep: 11, mode: 'duplicate_alias' as const, reference: 'JE-7741', checked: 'Looked at both entries in QuickBooks.', reason: 'Same entry twice.' };

describe('the lineage row', () => {
  it('says "New · no predecessor" for no predecessor and draws nothing without a lineage', () => {
    expect(lineageRow({ lineage_id: 11, predecessor_id: null }, data().claims)).toBe('New · no predecessor');
    expect(lineageRow({ lineage_id: null, predecessor_id: null }, data().claims)).toBeNull();
  });
  it('names the earlier capture only when its claim is served, and never draws an id', () => {
    expect(lineageRow({ lineage_id: 11, predecessor_id: 13 }, data().claims)).toBe('Continues an earlier capture · JE-8820');
    expect(lineageRow({ lineage_id: 11, predecessor_id: 99 }, data().claims)).toBe('Continues an earlier capture');
    expect(lineageRow({ lineage_id: 11, predecessor_id: 99 }, data().claims)).not.toMatch(/\d{2}/);
  });
});

describe('the packets', () => {
  it('keeps those whose members include this lineage or the one in conflict, newest version first', () => {
    const other = packet({ id: 6, reference: 'JE-1', members: [{ lineage_id: 40, disposition: 'selected' }, { lineage_id: 41, disposition: 'retired' }] });
    const v2 = packet({ id: 7, version: 2 });
    const viaConflict = packet({ id: 8, version: 3, members: [{ lineage_id: 12, disposition: 'selected' }, { lineage_id: 50, disposition: 'retired' }] });
    const got = packetsFor(data([packet(), other, v2, viaConflict]), { lineage_id: 11, conflict_id: 12 });
    expect(got.map((p) => p.id)).toEqual([8, 7, 5]);
    expect(packetsFor(data([packet()]), { lineage_id: null, conflict_id: null })).toEqual([]);
  });
  it('the predecessor is null with no packet for the reference, and the highest version otherwise', () => {
    expect(predecessorFor(data(), 'JE-7741')).toBeNull();
    expect(predecessorFor(data([packet({ id: 5, version: 1 }), packet({ id: 9, version: 2 }), packet({ id: 6, reference: 'JE-1', version: 7 })]), 'JE-7741')).toBe(9);
    expect(predecessorFor(data([packet({ id: 9, version: 2 }), packet({ id: 5, version: 1 })]), 'JE-7741')).toBe(9);
  });
  it('states and the verdicts each state still offers', () => {
    expect(stateLine(packet())).toBe('Waiting for review');
    expect(stateLine(packet({ last_verdict: 'confirm', current_reviewed: true }))).toBe('Confirmed');
    expect(stateLine(packet({ last_verdict: 'confirm', current_reviewed: false }))).toBe('Confirmed earlier; needs review again');
    expect(stateLine(packet({ last_verdict: 'return' }))).toBe('Returned');
    expect(stateLine(packet({ last_verdict: 'withdraw' }))).toBe('Withdrawn');
    expect(verdictsFor(packet())).toEqual(['confirm', 'return', 'withdraw']);
    expect(verdictsFor(packet({ last_verdict: 'confirm' }))).toEqual(['withdraw']);
    expect(verdictsFor(packet({ last_verdict: 'return' }))).toEqual([]);
    expect(verdictsFor(packet({ last_verdict: 'withdraw' }))).toEqual([]);
  });
});

describe('the propose form', () => {
  it('opens with nothing ticked, kept, chosen or typed, and each requirement holds the button in turn', () => {
    const d = data();
    expect(emptyPropose()).toEqual({ ticked: [], keep: null, mode: '', reference: '', checked: '', reason: '' });
    expect(proposeHeld(d, emptyPropose())).toBe('Tick at least two captures.');
    expect(proposeHeld(d, { ...emptyPropose(), ticked: [11] })).toBe('Tick at least two captures.');
    expect(proposeHeld(d, { ...full, keep: null })).toBe('Choose the capture to keep.');
    expect(proposeHeld(d, { ...full, keep: 13 })).toBe('Choose the capture to keep.');
    expect(proposeHeld(d, { ...full, mode: '' })).toBe('Choose what kind of resolution this is.');
    expect(proposeHeld(d, { ...full, reference: '' })).toBe('Choose the reference.');
    expect(proposeHeld(d, { ...full, reference: 'JE-8820' })).toBe('Choose the reference.');
    expect(proposeHeld(d, { ...full, checked: '  ' })).toBe('Write what you checked.');
    expect(proposeHeld(d, { ...full, checked: 'x'.repeat(4001) })).toMatch(/4000/);
    expect(proposeHeld(d, { ...full, checked: 'x'.repeat(4000) })).toBeNull();
    expect(proposeHeld(d, { ...full, reason: '' })).toBe('Write a reason.');
    expect(proposeHeld(d, { ...full, reason: 'x'.repeat(401) })).toMatch(/400/);
    expect(proposeHeld(d, { ...full, reason: 'x'.repeat(400) })).toBeNull();
  });
  it('offers only the distinct non-null references of the ticked captures', () => {
    const d = data();
    expect(referenceChoices(tickedClaims(d, { ...full, ticked: [11, 12] }))).toEqual(['JE-7741', 'JE-7741-A']);
    expect(referenceChoices(tickedClaims(d, { ...full, ticked: [12, 13] }))).toEqual(['JE-7741', 'JE-8820']);
  });
  it('the body: members in served order, retired a proper subset without the kept one, predecessor from the read, no null where a value is needed', () => {
    const body = proposeBody(data([packet({ id: 5, version: 1 }), packet({ id: 9, version: 2 })]), { ...full, ticked: [12, 11, 13], keep: 12 }, 77);
    expect(body).toEqual({ action: 'propose', case_revision: 9, selected_id: 12, retired_ids: [11, 13], member_ids: [11, 12, 13], mode: 'duplicate_alias', reference: 'JE-7741', predecessor_id: 9, evidence_id: 77, reason: 'Same entry twice.' });
    expect(body.retired_ids).not.toContain(body.selected_id);
    expect(body.retired_ids.length).toBeLessThan(body.member_ids.length);
    expect(proposeBody(data(), full, 1).predecessor_id).toBeNull();
  });
});

describe('re-check and restart', () => {
  const read = { expected_revision: 8, case_revision: 41, verified: null } as unknown as LiveIncumbentReference;
  const verified = { ...read, verified: {} } as unknown as LiveIncumbentReference;
  it('Re-check only when the source is verified; Restart only when the context says cancelled; none without a state', () => {
    expect(resolutionCommands(read, { workId: 1 })).toEqual([]);
    expect(resolutionCommands(verified, { workId: 1 }).map((c) => c.id)).toEqual(['ledger.recheck']);
    expect(resolutionCommands(read, { workId: 1, state: 'cancelled' }).map((c) => c.id)).toEqual(['ledger.restart']);
    expect(resolutionCommands(read, { workId: 1, state: 'processing' })).toEqual([]);
  });
  it('the body is the action, the readback tokens and the reason; the inputs hold only the reason', () => {
    const [recheck] = resolutionCommands(verified, { workId: 4227 });
    expect(recheck.url).toBe('/api/v1/work/4227/incumbent-reference');
    expect(recheck.body({ reason: 'The source changed.' })).toEqual({ action: 'recheck', expected_revision: 8, case_revision: 41, reason: 'The source changed.' });
    const [restart] = resolutionCommands(read, { workId: 4228, state: 'cancelled' });
    expect(restart.body({ reason: 'Start again.' })).toEqual({ action: 'restart', expected_revision: 8, case_revision: 41, reason: 'Start again.' });
    expect(recheck.idempotency).toEqual({ field: null, value: null });
  });
});

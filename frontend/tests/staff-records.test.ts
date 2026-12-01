import { describe, expect, it } from 'vitest';

import { askPersonText, REFUSAL_SENTENCES, refusalOf, startLineLabel } from '@/features/start-work/refusals';
import { referenceOf, referenceProblem, REFERENCE_HINT } from '@/features/start-work/engine/schema';
import { missingOf, jsonBody } from '@/features/start-work/engine/body';
import { planOf } from '@/features/start-work/engine/plan';
import { meetingReference } from '@/features/start-work/engine/engine';
import { pmoMinutes } from '@/features/start-work/lines/pmoMinutes';
import { EMPTY_DRAFT, recordCommand, recordedLine, recordHeld, recordInputs, whoMayRecord, type StaffRecords, type StaffStep } from '@/features/staff-records/staffRecords';

const CASE = '00000000-0000-4000-8000-000000000001';

describe('a refused start in our words, with its next step', () => {
  it('gives each code a sentence and keeps the server next step', () => {
    for (const code of Object.keys(REFUSAL_SENTENCES)) expect(refusalOf({ code, message: 'native sentence' })?.sentence).toBe(REFUSAL_SENTENCES[code]);
    const r = refusalOf({ code: 'rfp_intake_missing', message: 'Log this case RFP intake first', next: { action: 'start_line', line: 'received-bid', case_id: CASE } });
    expect(r?.sentence).toBe('The received RFP has to be logged on this project first.');
    expect(r?.next).toEqual({ action: 'start_line', line: 'received-bid', case_id: CASE });
  });
  it('knows no sentence for an unlisted code, and drops a next step it cannot read', () => {
    expect(refusalOf({ code: 'something_new', message: 'x' })).toBeNull();
    expect(refusalOf(undefined)).toBeNull();
    for (const next of [{ action: 'open_work', work_id: 0 }, { action: 'open_work', work_id: '5' }, { action: 'jump', url: '//evil' }, { action: 'start_line', line: 3 }, 'x']) {
      expect(refusalOf({ code: 'existing_work', message: 'x', next })?.next).toBeNull();
    }
    expect(refusalOf({ code: 'existing_work', message: 'x' })?.next).toBeNull();
  });
  it('says who can act when the next step is a person, and names the earlier step', () => {
    expect(askPersonText({ action: 'ask_person', name: 'Tunde Bello', role: 'PM' })).toBe('Only Tunde Bello (PM) can start this.');
    expect(askPersonText({ action: 'ask_person', name: 'Tunde Bello', role: null })).toBe('Only Tunde Bello can start this.');
    expect(askPersonText({ action: 'ask_person', name: null, role: 'PM' })).toBe('Only the person who started it can continue it.');
    expect(startLineLabel('received-bid', 'Yaba Learning')).toBe('Log the received RFP for Yaba Learning');
    expect(startLineLabel('engagement/v1', null)).toBe('Capture the initial engagement');
  });
});

const served = (reference: Record<string, unknown>, required: string[]) => ({
  type: 'object',
  required,
  properties: { reference, intake: { type: 'object', properties: {} } },
});
const PATTERN = '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$';

describe('the reference check before sending', () => {
  const rule = referenceOf(served({ type: 'string', maxLength: 100, pattern: PATTERN }, ['reference', 'intake']));
  it('refuses spaces, slashes, a leading dot, controls and the empty-after-trim forms, and accepts the allowed characters', () => {
    for (const bad of ['has space', ' lead', 'trail ', '../x', 'a/b', '.hidden', '-dash', 'a\nb', 'a\u0000b', 'ａｂｃ', 'a%20b', 'a#b', 'x'.repeat(101)]) expect(referenceProblem(rule, bad), JSON.stringify(bad)).toBe(REFERENCE_HINT);
    for (const ok of ['A1', 'INV-2026.01:b_c', 'x'.repeat(100)]) expect(referenceProblem(rule, ok)).toBeNull();
    expect(referenceProblem(rule, '')).toBeNull();
  });
  it('does nothing where the schema serves no pattern', () => {
    expect(referenceProblem(referenceOf(served({ type: 'string', maxLength: 160 }, ['reference'])), 'has space')).toBeNull();
  });
  it('reads optional from the schema`s required list', () => {
    expect(rule?.optional).toBe(false);
    expect(referenceOf(served({ type: 'string' }, ['intake']))?.optional).toBe(true);
  });
});

describe('minutes: reference is optional and a meeting fills it in', () => {
  const schema = {
    type: 'object',
    required: ['intake'],
    properties: {
      reference: { type: 'string', maxLength: 160 },
      intake: { type: 'object', required: ['data'], properties: { data: { type: 'object', required: ['template_id', 'audience'], properties: { template_id: { type: 'integer' }, audience: { enum: ['internal', 'client'] }, meeting_version_id: { anyOf: [{ type: 'integer' }, { type: 'null' }] } } } } },
    },
  };
  const plan = planOf({ ...(pmoMinutes as unknown as object), key: 'pmo-minutes/v1', drawerTitle: '', startLabel: '', strip: 'data.', labels: { template_id: { label: 'Template' }, meeting_version_id: { label: 'Meeting' }, audience: { label: 'Audience' } }, sources: { template_id: { kind: 'sources', field: 'data.template_id' }, meeting_version_id: { kind: 'sources', field: 'data.meeting_version_id' } }, needs: ['template_id', 'audience'] } as never, schema);
  it('does not ask for a reference and sends none when empty', () => {
    if (plan === 'unsupported') throw new Error('unsupported');
    expect(missingOf(plan, { template_id: { value: '1', label: 'T' }, audience: 'internal' }).map((m) => m.name)).not.toContain('reference');
    const body = jsonBody('pmo-minutes/v1', plan, { template_id: { value: '1', label: 'T' }, audience: 'internal' }, { caseId: CASE, caseRevision: 4, idempotencyKey: 'k' }) as Record<string, unknown>;
    expect('reference' in body).toBe(false);
  });
  it('reads the meeting`s reference from its label', () => {
    expect(meetingReference('Kick-off (MTG-0004), v2, 1 Dec 2026')).toBe('MTG-0004');
    expect(meetingReference('Sync (weekly) (MTG-5), v1, 3 Nov 2026')).toBe('MTG-5');
    expect(meetingReference('No reference here')).toBeUndefined();
    expect(meetingReference(undefined)).toBeUndefined();
  });
});

const step = (patch: Partial<StaffStep> = {}): StaffStep => ({
  key: 'change:Engineering Lead', for_role: 'Engineering Lead', label: 'Engineering Lead decision', status: 'Waiting', can_record: true, recorders: ['Amara Eze'], held_reason: null,
  url: '/api/v1/work/14201/staff-records', action: 'record_change_decision', verdicts: ['approve', 'return'], channels: ['email', 'meeting'], ...patch,
});
const FULL = { ...EMPTY_DRAFT, verdict: 'approve' as const, reportedBy: ' Kemi   Adeyemi ', reportedAt: '2026-12-01T09:30', channel: 'email', proof: '7901', note: ' Approved by email. ' };
const NOW = new Date('2026-12-01T12:00:00Z');

describe('recording a decision for a role with no login', () => {
  it('needs every part, including the proof, before it can be sent', () => {
    expect(recordHeld(step(), FULL, [7901, 7902], NOW)).toBeNull();
    expect(recordHeld(step(), { ...FULL, verdict: undefined }, [7901], NOW)).toBe('Choose the decision that was reported.');
    expect(recordHeld(step(), { ...FULL, verdict: 'reject' }, [7901], NOW)).toBe('Choose the decision that was reported.');
    expect(recordHeld(step(), { ...FULL, reportedBy: '  ' }, [7901], NOW)).toBe('Name the person who reported it.');
    expect(recordHeld(step(), { ...FULL, reportedAt: '' }, [7901], NOW)).toBe('Say when they reported it.');
    expect(recordHeld(step(), { ...FULL, reportedAt: '2027-01-01T00:00' }, [7901], NOW)).toBe('The time they reported it can’t be in the future.');
    expect(recordHeld(step(), { ...FULL, channel: undefined }, [7901], NOW)).toBe('Say how it reached you.');
    expect(recordHeld(step(), { ...FULL, channel: 'carrier pigeon' }, [7901], NOW)).toBe('Say how it reached you.');
    expect(recordHeld(step(), FULL, [], NOW)).toBe('No proof file is recorded for this case yet.');
    expect(recordHeld(step(), { ...FULL, proof: undefined }, [7901], NOW)).toBe('Choose the proof of the decision.');
    expect(recordHeld(step(), { ...FULL, proof: '999' }, [7901], NOW)).toBe('Choose the proof of the decision.');
    expect(recordHeld(step(), { ...FULL, note: ' ' }, [7901], NOW)).toBe('Add a note.');
  });
  it('is never open to someone who may not record it: the reason is the step`s own', () => {
    expect(recordHeld(step({ can_record: false, held_reason: 'No Project Manager is assigned.' }), FULL, [7901], NOW)).toBe('No Project Manager is assigned.');
    expect(whoMayRecord(step({ can_record: false, recorders: ['Tunde Bello', 'Ife Obi'] }))).toBe('Only Tunde Bello, Ife Obi can record this.');
    expect(whoMayRecord(step({ can_record: false, recorders: [] }))).toBe('No one is set up to record this yet.');
    expect(whoMayRecord(step())).toBeNull();
  });
  it('builds the body from the step and the draft, with the tokens and version from the reads', () => {
    const staff: StaffRecords = { expected_revision: 6, case_revision: 41, line: 'change', steps: [step()], records: [] };
    const command = recordCommand(14201, staff, 41)!;
    const body = command.body(recordInputs(step(), FULL));
    expect(body).toEqual({
      role: 'Engineering Lead', verdict: 'approve', reported_by: 'Kemi Adeyemi', reported_at: new Date('2026-12-01T09:30').toISOString(), received_via: 'email', evidence_id: 7901, note: 'Approved by email.',
      action: 'record_change_decision', expected_revision: 6, case_revision: 41, change_version_id: 41,
    });
    expect(command.url).toBe('/api/v1/work/14201/staff-records');
    expect(recordCommand(14201, staff, null)!.disabledReason).toBeTruthy();
    expect(recordCommand(14201, { ...staff, steps: [step({ action: null })] }, 41)).toBeNull();
    expect(recordCommand(14201, null, 41)).toBeNull();
  });
  it('reads the history as who recorded it for whom, when and how', () => {
    const record = { id: 1, for_role: 'Engineering Lead', outcome: 'approve', reported_by: 'Kemi', reported_at: '2026-12-01T09:30:00Z', received_via: 'email', evidence_id: 7901, recorded_by: 'Tunde', recorded_at: '2026-12-01T10:00:00Z', label: 'Recorded by Tunde for Engineering Lead' };
    expect(recordedLine(record)).toBe('Recorded by Tunde for Engineering Lead · 1 Dec, by email');
    expect(recordedLine({ ...record, reported_at: null, received_via: null })).toBe('Recorded by Tunde for Engineering Lead · 1 Dec');
    expect(recordedLine({ ...record, reported_at: null, recorded_at: 'nonsense', received_via: null })).toBe('Recorded by Tunde for Engineering Lead');
  });
});

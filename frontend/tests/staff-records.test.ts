import { describe, expect, it } from 'vitest';

import { askPersonText, REFUSAL_SENTENCES, refusalOf, startLineLabel } from '@/features/start-work/refusals';
import { referenceOf, referenceProblem, REFERENCE_HINT } from '@/features/start-work/engine/schema';
import { missingOf, jsonBody } from '@/features/start-work/engine/body';
import { planOf } from '@/features/start-work/engine/plan';
import { meetingReference } from '@/features/start-work/engine/engine';
import { pmoMinutes } from '@/features/start-work/lines/pmoMinutes';
import { EMPTY_DRAFT, recordCommand, recordedLine, recordHeld, recordInputs, stepCommandId, stepCommands, whoMayRecord, type StaffRecords, type StaffStep } from '@/features/staff-records/staffRecords';
import { approvalLine, decisionCommands, decisionSections, myTurn, noteHeld, type Decisions } from '@/features/costing/commercialDecisions';

const CASE = '00000000-0000-4000-8000-000000000001';

describe('a refused start in our words, with its next step', () => {
  it('gives each code a sentence and keeps the server next step', () => {
    for (const code of Object.keys(REFUSAL_SENTENCES).filter((c) => c !== 'action_unavailable')) expect(refusalOf({ code, message: 'native sentence' })?.sentence).toBe(REFUSAL_SENTENCES[code]);
    const r = refusalOf({ code: 'rfp_intake_missing', message: 'Log this case RFP intake first', next: { action: 'start_line', line: 'received-bid', case_id: CASE } });
    expect(r?.sentence).toBe('This project has no received RFP logged yet. Log the received RFP first.');
    expect(r?.next).toEqual({ action: 'start_line', line: 'received-bid', case_id: CASE });
  });
  it('shows the reason the server gives for an unavailable action, and the generic sentence only when it gives none', () => {
    expect(refusalOf({ code: 'action_unavailable', message: 'This project has no won bid yet.' })?.sentence).toBe('This project has no won bid yet.');
    expect(refusalOf({ code: 'action_unavailable', message: '  ' })?.sentence).toBe(REFUSAL_SENTENCES.action_unavailable);
    expect(refusalOf({ code: 'action_unavailable' })?.sentence).toBe(REFUSAL_SENTENCES.action_unavailable);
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
    expect(startLineLabel('received-bid', 'Yaba Learning')).toBe('Log the received RFP');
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
  url: '/api/v1/work/14201/staff-records', action: 'record_change_decision', verdicts: ['approve', 'return'], channels: ['email', 'meeting'], subject_id: null, ...patch,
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
    const staff: StaffRecords = { expected_revision: 6, case_revision: 41, line: 'change', steps: [step()], records: [], proofs: [] };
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

describe('3 Dec 2026: steps recorded through their own subject (planning department owners, the monthly review)', () => {
  const department = step({ key: 'planning:7', for_role: 'Product Owner', label: 'Product Owner decision', action: 'record_department_decision', verdicts: ['approve', 'reject'], subject_id: 7 });
  const review = step({ key: 'leadership:22', for_role: 'PMO Lead', label: 'Monthly report review', action: 'record_leadership_review', verdicts: ['approve', 'return', 'reject'], subject_id: 22 });
  const staff: StaffRecords = { expected_revision: 5, case_revision: 30, line: 'planning', steps: [department, review], records: [], proofs: [{ id: 648, version: 1, kind: 'client_feedback' }] };
  it('sends the subject from the step and no role: the role is the subject`s own', () => {
    const [first, second] = stepCommands(43, staff);
    expect(first.id).toBe(stepCommandId(department));
    expect(first.body(recordInputs(department, FULL))).toEqual({
      verdict: 'approve', reported_by: 'Kemi Adeyemi', reported_at: new Date('2026-12-01T09:30').toISOString(), received_via: 'email', evidence_id: 7901, note: 'Approved by email.',
      action: 'record_department_decision', expected_revision: 5, case_revision: 30, request_id: 7,
    });
    expect(second.body(recordInputs(review, FULL))).toMatchObject({ action: 'record_leadership_review', version_id: 22 });
    expect('role' in second.body(recordInputs(review, FULL))).toBe(false);
  });
  it('describes nothing for a change step (its subject comes from the change read) or no read', () => {
    expect(stepCommands(43, { ...staff, steps: [step()] })).toEqual([]);
    expect(stepCommands(43, null)).toEqual([]);
    expect(stepCommands(43, { ...staff, steps: [{ ...department, subject_id: null }] })[0].disabledReason).toBeTruthy();
  });
});

describe('5 Dec 2026: commercial approvals, PM then PMO Lead then Finance then CEO', () => {
  const read = (patch: Partial<Decisions> = {}): Decisions => ({
    expected_revision: 8, case_revision: 121, proposal_number: 3, verdicts: ['approve', 'return', 'reject'], document_version_id: null, can_review_document: false,
    approvals: [
      { role: 'PM', status: 'approved', by: 'Tunde Bello', at: '2026-12-03T09:00:00Z', can_decide: false },
      { role: 'PMO Lead', status: 'waiting', by: null, at: null, can_decide: true },
      { role: 'Finance', status: 'not_yet', by: null, at: null, can_decide: false },
      { role: 'CEO', status: 'not_yet', by: null, at: null, can_decide: false },
    ],
    ...patch,
  });
  it('says who approved, whose turn it is and what comes after', () => {
    const d = read();
    expect(approvalLine(d.approvals[0], d.approvals)).toMatch(/^Approved by Tunde Bello/);
    expect(approvalLine(d.approvals[1], d.approvals)).toBe('Waiting for your approval');
    expect(approvalLine(d.approvals[2], d.approvals)).toBe('After the PMO Lead');
    expect(approvalLine(d.approvals[3], d.approvals)).toBe('After Finance');
    expect(decisionSections(d)[0].title).toBe('Commercial approvals · proposal 3');
    expect(decisionSections(read({ approvals: [] }))[0].items[0].text).toBe('No proposal is ready for approval yet.');
  });
  it('offers only the approval the read says is the reader`s, with its role fixed', () => {
    const [decide] = decisionCommands(read(), { workId: 4 });
    expect(myTurn(read())?.role).toBe('PMO Lead');
    expect(decide.body({ verdict: 'approve', note: 'ok' })).toEqual({ verdict: 'approve', note: 'ok', role: 'PMO Lead', action: 'decide', expected_revision: 8, case_revision: 121 });
    const none = read({ approvals: read().approvals.map((row) => ({ ...row, can_decide: false })) });
    expect(decisionCommands(none, { workId: 4 })).toEqual([]);
    const sow = decisionCommands(read({ approvals: none.approvals, can_review_document: true, document_version_id: 20 }), { workId: 4 });
    expect(sow[0].body({ verdict: 'approve', note: 'ok' })).toMatchObject({ action: 'review_document', version_id: 20 });
    expect(noteHeld(' ')).toBe('Write a note first.');
    expect(noteHeld('fine')).toBeNull();
  });
});

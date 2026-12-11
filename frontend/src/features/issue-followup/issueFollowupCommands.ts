// F-111B: the issue page's writes (SCR-30 part 2), described and checked here, sent by useWorkCommand from IssueFollowupActions.
// Which control is drawn comes from the follow-up read's flags only: the page has no rule about who may act. Revision tokens come
// from the read named under each command and are never defaulted to 0; a command with no usable token is held with a reason and
// never sent. Nothing a person types is a revision, a key, a case id or an issue id: those are the descriptor's own.
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import { newIdempotencyKey } from '@/features/start-work/intake';
import type { paths } from '@/api/live-schema';

import { watIso } from '@/features/response/labels';

import { messageSteps } from './messageSteps';
import type { Followup, IssueMessages, Readback, ReadFailed } from './model';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type Register = Get<'/api/v1/projects/{case_id}/issues'>;
export type Ctx = Pick<LineContext, 'workId' | 'caseId' | 'revision'>;

export const IDS = {
  respond: 'issue-followup.respond',
  reply: 'issue-followup.reply',
  assign: 'issue-followup.assign',
  prepare: 'issue-followup.prepare',
  edit: 'issue-followup.edit',
  review: 'issue-followup.review',
  release: 'issue-followup.release',
  lookup: 'issue-followup.lookup',
  beginManual: 'issue-followup.begin_manual',
  attest: 'issue-followup.attest',
  cancel: 'issue-followup.cancel',
} as const;
/** The sends whose result may be unknown after a lost answer: the message controls lock until a re-read shows something new. */
export const UNCERTAIN_IDS: ReadonlySet<string> = new Set([IDS.release, IDS.beginManual, IDS.attest, IDS.lookup, IDS.cancel]);

export const NO_VERSION = 'We don’t have this issue’s current version yet. Reload and try again.';
export const NO_PROOF = 'No proof is available to attach.';
export const NO_OWNERS = 'No one can be chosen.';
export const UNCERTAIN = 'We couldn’t confirm that this happened. Check what happened before trying again.';

export const LIMITS = { note: 2000, nextAction: 1000, reason: 2000, party: 160, source: 240, draft: 3000, reference: 160 } as const;

/** The schema's role list ("Acting as"); no read serves the person's own role for these steps, so the server decides (Question B3). */
export const ROLES = [
  'HR', 'PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Product', 'Product Owner', 'Engineering', 'Engineering Lead', 'Security Manager', 'Client', 'QA', 'PMO', 'CTO', 'Security Lead', 'Finance', 'BaaS', 'Data', 'Legal', 'Support', 'Reconciliation', 'Process User', 'Automation Team',
] as const;
export const OPERATIONS = [
  { value: 'acknowledge', label: 'Acknowledge' },
  { value: 'start', label: 'Started' },
  { value: 'progress', label: 'Progress update' },
  { value: 'resolve', label: 'Fixed' },
] as const;
/** The types on offer: before the owner has acknowledged, Acknowledge, Started and Progress; after, Progress and Fixed (the PM then confirms it is resolved). */
export const operationsFor = (acknowledged: boolean) => OPERATIONS.filter((o) => (acknowledged ? o.value === 'progress' || o.value === 'resolve' : o.value !== 'resolve'));
/** A fix is proved by a document of the kind the register keeps as the resolution. */
export const FIX_KIND = 'resolution';
export const CHANNELS = [
  { value: 'email', label: 'Email' },
  { value: 'whatsapp', label: 'WhatsApp' },
  { value: 'ticket', label: 'Ticket' },
  { value: 'meeting', label: 'Meeting' },
  { value: 'phone', label: 'Phone' },
  { value: 'document', label: 'Document' },
] as const;
export const SEND_CHANNELS = CHANNELS.filter((c) => c.value === 'email' || c.value === 'whatsapp' || c.value === 'ticket');

const failed = (m: Readback['messages']): m is ReadFailed => 'error' in m;
const isOpen = (f: Followup) => f.issue.status === 'Open' || f.issue.status === 'In Progress';

/** Which write controls are drawn. Hidden, never disabled, when the flag is false; a Resolved or Closed issue has no write control. */
export function controls(r: Readback) {
  const f = r.followup;
  const open = isOpen(f);
  return {
    // the server offers response_task only to the assigned owner; an internal (named person) owner has no team recorder, so can_record is a team-only test
    // after an earlier update was checked there is no open task; the named owner reports again (`can_report`, the server's own test)
    update: open && (f.team.mode === 'internal' || f.team.can_record) && (f.response_task !== null || f.can_report === true),
    reply: open && f.team.can_record && f.response_task === null && f.team.assignment_id !== null,
    assign: open && (f.can_request_update || f.team.assignment_id === null),
    message: open && f.can_request_update && !failed(r.messages),
  };
}

const unusable = (ctx: Ctx, ...tokens: (number | null | undefined)[]) => (ctx.revision === null || tokens.some((t) => t === null || t === undefined) ? { disabledReason: NO_VERSION } : {});
const projectUrl = (ctx: Ctx, f: Followup, tail: string) => `/api/v1/projects/${ctx.caseId}/issues/${f.issue.id}/${tail}`;

/** Post an owner update. With a team owner the body carries `team_reply` with the uuid made once for this descriptor. */
export function respondCommand(r: Readback, ctx: Ctx): CommandDescriptor | null {
  const f = r.followup;
  const task = f.response_task;
  if (!controls(r).update || (!task && !f.can_report)) return null;
  const team = f.team.mode === 'team';
  const key = team ? newIdempotencyKey() : null;
  const base = makeCommand({
    id: IDS.respond,
    label: 'Post update',
    url: `/api/v1/work/${ctx.workId}/issue-followup`,
    tokens: { expected_revision: f.expected_revision, case_revision: f.case_revision, task_revision: task ? task.revision : null },
    fixed: { task_id: task ? task.id : null, ...(team ? {} : { team_reply: null }) },
    successStatuses: [200],
    ...unusable(ctx, f.expected_revision, f.case_revision, ...(task ? [task.revision] : [])),
  });
  if (!team) return base;
  const noOwner = f.team.assignment_id === null ? { disabledReason: 'This issue has no owner to record a reply for.' } : {};
  return {
    ...base,
    ...noOwner,
    idempotency: { field: 'operation_key', value: key },
    body: (inputs) => {
      const reply = (inputs.team_reply ?? {}) as Record<string, unknown>;
      return { ...base.body({ ...inputs, team_reply: undefined }), team_reply: { assignment_id: f.team.assignment_id, operation_key: key, ...reply } };
    },
  };
}

/** Record the owner's independently captured reply. Never sent while a response task exists (the update form is the one path then). */
export function replyCommand(r: Readback, ctx: Ctx): CommandDescriptor | null {
  const f = r.followup;
  if (!controls(r).reply || f.team.assignment_id === null) return null;
  return makeCommand({
    id: IDS.reply,
    label: 'Record the reply',
    url: projectUrl(ctx, f, 'team-replies'),
    tokens: { case_revision: f.case_revision },
    action: null,
    keyField: 'operation_key',
    fixed: { state_id: f.issue.state_id, assignment_id: f.team.assignment_id, fix_id: null, root_cause_id: null, resolution_role: null },
    successStatuses: [201],
    ...unusable(ctx, f.case_revision),
  });
}

/** Set an internal owner. The token is the register read's, taken when the form opened (null until it answers). */
export function assignCommand(r: Readback, ctx: Ctx, register: Pick<Register, 'case_revision'> | null): CommandDescriptor | null {
  const f = r.followup;
  if (!controls(r).assign) return null;
  return makeCommand({
    id: IDS.assign,
    label: 'Set the owner',
    url: projectUrl(ctx, f, 'assignment'),
    tokens: { case_revision: register?.case_revision ?? null },
    action: null,
    fixed: { state_id: f.issue.state_id, work_id: ctx.workId, source_id: f.source_id },
    successStatuses: [201],
    ...unusable(ctx, register?.case_revision),
  });
}

/** The message steps on offer, one descriptor each (a step is described only when the structure of the newest item offers it). */
export function messageCommands(r: Readback, ctx: Ctx): CommandDescriptor[] {
  const m = r.messages;
  if (!controls(r).message || failed(m)) return [];
  const f = r.followup;
  const { current, steps } = messageSteps(m);
  const url = projectUrl(ctx, f, 'messages');
  const common = { url, tokens: { case_revision: m.case_revision }, successStatuses: [201] as 201[], ...unusable(ctx, m.case_revision) };
  const out: CommandDescriptor[] = [];
  const has = (s: (typeof steps)[number]) => steps.includes(s);
  if (has('prepare')) out.push(makeCommand({ ...common, id: IDS.prepare, label: 'Prepare a message', keyField: 'operation_key', fixed: { state_id: m.state_id } }));
  if (current && has('edit')) out.push(makeCommand({ ...common, id: IDS.edit, label: 'Save the draft', keyField: 'operation_key', fixed: { state_id: m.state_id, draft_id: current.draft_id, kind: current.kind } }));
  if (current && has('review')) out.push(makeCommand({ ...common, id: IDS.review, label: 'Review', fixed: { draft_id: current.draft_id } }));
  if (current && current.review_id !== null && has('release')) out.push(makeCommand({ ...common, id: IDS.release, label: 'Send to the owner', fixed: { review_id: current.review_id, not_before: null } }));
  if (current && current.dispatch_id !== null && has('check')) {
    const dispatch = current.dispatch_id;
    out.push(makeCommand({ ...common, id: IDS.lookup, label: 'Check what happened', fixed: { dispatch_id: dispatch } }));
    out.push(makeCommand({ ...common, id: IDS.beginManual, label: 'Begin recording by hand', fixed: { dispatch_id: dispatch } }));
    out.push(makeCommand({ ...common, id: IDS.attest, label: 'Record what happened', fixed: { dispatch_id: dispatch } }));
    out.push(makeCommand({ ...common, id: IDS.cancel, label: 'Cancel the send', fixed: { dispatch_id: dispatch } }));
  }
  return out;
}

/** What the adapter describes from its readback: update or reply, and the message steps. Set an owner is described by the form
 *  once the register read has answered (its token is that read's). */
export function issueFollowupCommands(r: Readback, ctx: Ctx): CommandDescriptor[] {
  return [respondCommand(r, ctx), replyCommand(r, ctx), ...messageCommands(r, ctx)].filter((c): c is CommandDescriptor => c !== null);
}

// ---- the forms: what is typed, what holds the button, what is sent ----

export type ReplyFields = { party: string; channel: string; respondedAt: string; sourceRef: string };
export type UpdateForm = ReplyFields & { operation: string; note: string; nextAction: string; proof: string };
export const emptyUpdate = (nextAction = ''): UpdateForm => ({ operation: '', note: '', nextAction, proof: '', party: '', channel: '', respondedAt: '', sourceRef: '' });

const blank = (s: string) => s.trim() === '';
/** A datetime-local value read as WAT, like the rest of the app; null when blank, undefined when it is not a date. */
const instant = (local: string) => (blank(local) ? null : Number.isNaN(Date.parse(watIso(local))) ? undefined : watIso(local));

/** The first thing missing, named; null when the form may be sent. `team` adds who, how and the source reference. */
export function updateHeld(form: UpdateForm, team: boolean): string | null {
  if (!OPERATIONS.some((o) => o.value === form.operation)) return 'Choose the type of update.';
  if (form.operation === 'resolve' && !form.proof) return 'Choose the proof of the fix.';
  if (blank(form.note)) return 'Write the update.';
  if (form.note.length > LIMITS.note) return `The update is over ${LIMITS.note} characters.`;
  if (blank(form.nextAction)) return 'Write the next action.';
  if (form.nextAction.length > LIMITS.nextAction) return `The next action is over ${LIMITS.nextAction} characters.`;
  if (!team) return null;
  if (!form.proof) return 'Choose a proof.';
  if (blank(form.party)) return 'Say who replied.';
  if (form.party.length > LIMITS.party) return `Who replied is over ${LIMITS.party} characters.`;
  if (!CHANNELS.some((c) => c.value === form.channel)) return 'Choose how they replied.';
  if (instant(form.respondedAt) === undefined) return 'That date and time isn’t valid.';
  if (blank(form.sourceRef)) return 'Add the source reference.';
  if (form.sourceRef.length > LIMITS.source) return `The source reference is over ${LIMITS.source} characters.`;
  return null;
}

const replyFields = (form: ReplyFields) => ({ party: form.party.trim(), channel: form.channel, responded_at: instant(form.respondedAt) ?? null, source_ref: form.sourceRef.trim() });
const updateFields = (form: UpdateForm) => ({ operation: form.operation, note: form.note.trim(), next_action: form.nextAction.trim(), ...(form.proof ? { evidence_id: Number(form.proof) } : {}), ...(form.operation === 'resolve' ? { fix_id: Number(form.proof) } : {}) });
/** The inputs of an update. Revisions, keys, task, assignment, case and issue are the descriptor's. A team owner's reply goes under `team_reply`. */
export const updateInputs = (form: UpdateForm, team: boolean): Record<string, unknown> => (team ? { ...updateFields(form), team_reply: replyFields(form) } : updateFields(form));
/** The reply route takes the same reply fields at the top of the body. */
export const replyInputs = (form: UpdateForm): Record<string, unknown> => ({ ...updateFields(form), ...replyFields(form) });

/** `kind` and the two team fields matter only when the read serves `assignment` (API 1.27): the person says whether the owner is a person
 *  in the factory or an external team, and for a team chooses the team and the role the coordinator records as. Nothing is preselected. */
export type OwnerForm = { owner: string; reason: string; proof: string; kind: string; team: string; role: string };
export const emptyOwner = (): OwnerForm => ({ owner: '', reason: '', proof: '', kind: '', team: '', role: '' });
/** What the server keeps with an owner set from the issue's own record (no upload): who set it and when are recorded with it. */
export const OWNER_REASON = 'Owner set on the issue page.';
/** A person needs no proof or reason (the issue's own record is the source); an external team does. */
export function ownerHeld(form: OwnerForm, owners: number, proofs: number, assignment: Followup['assignment'] = null): string | null {
  if (assignment) {
    if (form.kind !== 'person' && form.kind !== 'team') return 'Choose who owns it.';
    if (form.kind === 'team' && !assignment.teams.some((t) => t.key === form.team)) return 'Choose the team.';
    if (form.kind === 'team' && !assignment.recorder_roles.includes(form.role as never)) return 'Choose the role they record as.';
  }
  if (owners === 0) return NO_OWNERS;
  if (!form.owner) return 'Choose who will own this issue.';
  if (form.kind !== 'team') return null;
  if (blank(form.reason)) return 'Say why.';
  if (form.reason.length > LIMITS.reason) return `The reason is over ${LIMITS.reason} characters.`;
  if (proofs === 0) return NO_PROOF;
  return form.proof ? null : 'Choose a proof.';
}
export const ownerInputs = (form: OwnerForm): Record<string, unknown> => {
  const team = form.kind === 'team';
  return {
    mode: team ? 'team' : 'internal',
    team_key: team ? form.team : '',
    recorder_role: team ? form.role : '',
    recorder_id: Number(form.owner),
    reason: team ? form.reason.trim() : OWNER_REASON,
    ...(team ? { evidence_id: Number(form.proof) } : {}),
  };
};

const reasonHeld = (reason: string) => (blank(reason) ? 'Say why.' : reason.length > LIMITS.reason ? `The reason is over ${LIMITS.reason} characters.` : null);
const roleHeld = (role: string) => ((ROLES as readonly string[]).includes(role) ? null : 'Choose who you are acting as.');
const proofHeld = (proof: string, proofs: number) => (proofs === 0 ? NO_PROOF : proof ? null : 'Choose a proof.');

export const prepareHeld = (kind: string) => (kind === 'request' || kind === 'reminder' ? null : 'Choose whether to ask or remind.');
export function editHeld(body: string, proof: string, reason: string, proofs: number): string | null {
  if (blank(body)) return 'Write the message.';
  if (body.length > LIMITS.draft) return `The message is over ${LIMITS.draft} characters.`;
  return proofHeld(proof, proofs) ?? reasonHeld(reason);
}
export const reviewHeld = (role: string, proof: string, reason: string, proofs: number) => roleHeld(role) ?? proofHeld(proof, proofs) ?? reasonHeld(reason);
export const releaseHeld = (role: string, channel: string) => roleHeld(role) ?? (SEND_CHANNELS.some((c) => c.value === channel) ? null : 'Choose how to send it.');
export const cancelHeld = (role: string, reason: string) => roleHeld(role) ?? reasonHeld(reason);
export type AttestForm = { proof: string; reference: string; delivered: string; deliveredAt: string; checked: boolean };
export const emptyAttest = (): AttestForm => ({ proof: '', reference: '', delivered: '', deliveredAt: '', checked: false });
export function attestHeld(role: string, form: AttestForm, proofs: number): string | null {
  const r = roleHeld(role) ?? proofHeld(form.proof, proofs);
  if (r) return r;
  if (blank(form.reference)) return 'Add the reference.';
  if (form.reference.length > LIMITS.reference) return `The reference is over ${LIMITS.reference} characters.`;
  if (form.delivered !== 'yes' && form.delivered !== 'no') return 'Say whether it was delivered.';
  return instant(form.deliveredAt) === undefined ? 'That date and time isn’t valid.' : null;
}
export const attestInputs = (role: string, form: AttestForm): Record<string, unknown> => ({
  role,
  source_evidence_id: Number(form.proof),
  reference: form.reference.trim(),
  delivered: form.delivered === 'yes',
  delivered_at: instant(form.deliveredAt) ?? null,
  checked: form.checked,
});

/** The words under a finished press, told from the re-read (never the 200/201): the status and next action as served, "Delivered" only from a receipt. */
export type Done = 'update' | 'reply' | 'assign' | 'prepare' | 'edit' | 'review' | 'release' | 'lookup' | 'begin_manual' | 'attest' | 'cancel';
export function confirmation(done: Done, r: Readback): string {
  const f = r.followup;
  const now = `The issue is ${f.issue.status}. Next: ${f.next_action}`;
  if (done === 'update' || done === 'reply') return `Update recorded. ${now}`;
  if (done === 'assign') return f.team.assignment_id === null ? 'Owner request sent. The page still shows no owner.' : `Owner set: ${f.team.label}. ${now}`;
  const m: IssueMessages | null = failed(r.messages) ? null : r.messages;
  const c = m?.items[0];
  if (!c) return 'Done. The message history is not available to read back.';
  if (done === 'prepare' || done === 'edit') return 'Draft saved';
  if (done === 'review') return `Review recorded: ${c.verdict === 'approve' ? 'approved' : c.verdict === 'return' ? 'returned' : c.verdict === 'reject' ? 'rejected' : 'not shown yet'}`;
  if (c.receipt) return c.receipt.delivered ? 'Receipt recorded: delivered' : 'Receipt recorded: not delivered';
  if (done === 'release') return 'Sent. Waiting for the receipt';
  if (done === 'cancel') return `Cancel recorded. The message now reads: ${c.status}`;
  if (done === 'begin_manual') return 'Recording by hand has begun. No receipt yet';
  return 'No receipt yet';
}

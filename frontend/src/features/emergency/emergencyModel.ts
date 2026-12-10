// F-69: the emergency change line (pmo-emergency/v1, SCR-50) on the live work item. Turns GET /work/{id}/emergency (and, once an
// outcome exists, its follow-up changes) into the Section objects the workspace renderer draws, and describes the writes.
// Presentation only: a control is offered only for an action the read lists in `actions[]`; nothing here is a rule about who may
// act. Names and times come only from `authorization_history[]` and `outcome_history[]`. A value the read does not give reads
// Unknown or Not classified, never 0, "No" or "None". "Saved" is said only from the re-read.
import type { paths } from '@/api/live-schema';
import { formatDayTime } from '@/components';
import { makeCommand, type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';
import type { Item, Section } from '@/features/workspace/labels';

type Get<P extends keyof paths> = paths[P] extends {
  get: { responses: { 200: { content: { 'application/json': infer B } } } };
}
  ? B
  : never;
export type Emergency = Get<'/api/v1/work/{work_id}/emergency'>;
export type Followups = Get<'/api/v1/projects/{case_id}/emergency-outcomes/{outcome_id}/followups'>;
export type Action = Emergency['actions'][number];
export type Decision = Emergency['decisions'][number];
export type Proof = Emergency['evidence'][number];

/** The follow-up list as read: none asked (no outcome yet), hidden (403 or 404), failed, or the page. */
export type FollowupRead = { kind: 'none' } | { kind: 'hidden' } | { kind: 'failed' } | { kind: 'ok'; data: Followups };
export type Readback = { emergency: Emergency; followups: FollowupRead };

export const TEXT = {
  noProof: 'No proof is available yet.',
  locked: 'Check the page before trying again.',
  noToken: 'This can’t be changed right now.',
  noNote: 'Add a note',
  noVersion: 'The report isn’t drafted yet.',
  cantReview: 'You can’t review this report.',
  cantSeeFollowups: 'You can’t see the follow-up list.',
  followupsFailed: 'We couldn’t load the follow-up list.',
  noFollowups: 'No follow-up work recorded.',
  unconfirmed: 'We couldn’t confirm that this change was recorded.',
  stale: 'This changed while you were working. Check it and press again.',
  notClassified: 'Not classified',
  unknown: 'Unknown',
  notRecorded: 'Not recorded',
} as const;

export const NOTE_LIMIT = 4000;
export const FOLLOWUP_SHORT = 160;
export const MAX_CUSTOMERS = 2147483647;

export const IDS = {
  preauth: 'emergency.preauthorization_decision',
  authorize: 'emergency.authorize',
  capture: 'emergency.capture_outcome',
  review: 'emergency.record_review',
  decide: 'emergency.retrospective_decision',
  reconcile: 'emergency.reconcile_retrospective',
  report: 'review.document',
  followup: 'followup.create',
} as const;
export const ALL_IDS: string[] = Object.values(IDS);

const STAGE_WORDS: Record<string, string> = {
  preauthorization: 'Waiting for preauthorisation',
  refused: 'Preauthorisation refused',
  implementation: 'Ready to implement',
  retrospective: 'Retrospective',
  report: 'Report',
  complete: 'Report received',
  source: 'Not ready',
};
/** The stage in words; a stage with no words is shown as it came. */
export const stageWord = (stage: string) => (Object.hasOwn(STAGE_WORDS, stage) ? STAGE_WORDS[stage] : stage);

const STEPS = ['Preauthorise', 'Implement', 'Retrospective', 'Report'] as const;
/** The step a stage is at (1 to 4), or null for `source`, `refused` and an unknown stage. */
const STEP_OF: Record<string, number> = {
  preauthorization: 1,
  implementation: 2,
  retrospective: 3,
  report: 4,
  complete: 4,
};

/** 10 Dec 2026 (L12 boards): the line's five stations, as the tracking read names them. */
export type StationKey = 'happened' | 'preauth' | 'outcome' | 'retro' | 'report';
export const STATION_KEYS: StationKey[] = ['happened', 'preauth', 'outcome', 'retro', 'report'];
export const isStation = (key: string | null): key is StationKey => key !== null && (STATION_KEYS as string[]).includes(key);
/** The station to show when the work page does not say (its tracking read is not in): the one the read's stage and actions point at. */
export function stationOf(e: Emergency): StationKey {
  if (e.stage === 'complete' || e.stage === 'report') return 'report';
  if (e.stage === 'retrospective') return e.actions.includes('record_review') ? 'outcome' : 'retro';
  if (e.stage === 'implementation') return 'outcome';
  return 'preauth';
}
/** Whether the line has got as far as a station: before that its page says what it waits for, and draws nothing to do. */
export function reached(e: Emergency, key: StationKey): boolean {
  if (key === 'happened' || key === 'preauth') return true;
  if (key === 'outcome') return ['implementation', 'retrospective', 'report', 'complete'].includes(e.stage) || e.outcome_id !== null || e.actions.includes('capture_outcome');
  if (key === 'retro') return ['retrospective', 'report', 'complete'].includes(e.stage);
  return e.stage === 'report' || e.stage === 'complete';
}
export const WAITS_FOR: Record<StationKey, string> = {
  happened: '',
  preauth: '',
  outcome: 'This starts once the change is preauthorised and authorised.',
  retro: 'This starts once the outcome is recorded and confirmed.',
  report: 'This starts once the retrospective decision is recorded.',
};
/** A report section's name in plain words: "executive_summary" reads "Executive summary". */
export const headingWords = (heading: string) => {
  const words = heading.replaceAll('_', ' ').trim();
  return words === '' ? words : words[0].toUpperCase() + words.slice(1);
};

const PROOF_WORDS: Record<string, string> = {
  change_implementation: 'Implementation proof',
  post_implementation_review: 'Review proof',
  emergency_decision: 'Decision proof',
};
export const PROOF_KINDS = {
  preauth: 'emergency_decision',
  capture: 'change_implementation',
  review: 'post_implementation_review',
  decide: 'emergency_decision',
} as const;
export const proofLabel = (p: { kind: string; version: number }) => `${Object.hasOwn(PROOF_WORDS, p.kind) ? PROOF_WORDS[p.kind] : p.kind} · version ${p.version}`;
/** The evidence of one kind the read lists. */
export const proofsOf = (e: Emergency, kind: string): Proof[] => e.evidence.filter((p) => p.kind === kind);

export const VERDICT_WORD: Record<string, string> = {
  approve: 'Approved',
  return: 'Returned',
  reject: 'Refused',
};
const verdictWord = (v: string) => (Object.hasOwn(VERDICT_WORD, v) ? VERDICT_WORD[v] : v);

export const offers = (e: Emergency, action: Action) => e.actions.includes(action);
export const isRefused = (e: Emergency) => e.stage === 'refused' || e.decisions.some((d) => d.verdict === 'reject');
/** The newest row of a history (the highest id), or null. */
export const newest = <T extends { id: number }>(rows: T[]): T | null => rows.reduce<T | null>((best, r) => (best === null || r.id > best.id ? r : best), null);

const text = (id: string, value: string, extra: Partial<Item> = {}): Item => ({
  id,
  text: value,
  ...extra,
});
const fact = (id: string, label: string, value: string): Item => ({
  id,
  label,
  value,
});
const yesNo = (v: boolean | null) => (v === null ? TEXT.notClassified : v ? 'Yes' : 'No');
const roleWords = (d: { role: string; authority_role: string }) => (d.role === d.authority_role ? d.role : `${d.role} (${d.authority_role})`);

/** The four-step track from the stage, read only. */
export function trackItems(stage: string): Item[] {
  const at = STEP_OF[stage];
  if (stage === 'refused') return STEPS.map((name, i) => text(`step-${i}`, `${i + 1} ${name}`, i === 0 ? { tag: { label: 'Refused', tone: 'stopped' } } : { status: 'not_yet' }));
  if (at === undefined) return [];
  return STEPS.map((name, i) =>
    text(`step-${i}`, `${i + 1} ${name}`, {
      status: stage === 'complete' || i + 1 < at ? 'done' : i + 1 === at ? 'now' : 'next',
    }),
  );
}

function impactSection(e: Emergency): Section | null {
  const i = e.outcome_impact;
  if (!i) return null;
  return {
    key: 'impact',
    kind: 'facts',
    title: 'Impact',
    items: [
      fact('customers', 'Customers affected', i.customers_affected === null ? TEXT.unknown : String(i.customers_affected)),
      fact('side-effects', 'Side effects', i.side_effects === null ? TEXT.unknown : i.side_effects.trim() === '' ? TEXT.notRecorded : i.side_effects),
    ],
  };
}

/** What the page draws from the read, in order: the header facts, the track, then the board the read's stage and actions name. */
export function emergencySections(r: Readback): Section[] {
  const e = r.emergency;
  const out: Section[] = [];
  const tone = e.stage === 'refused' ? 'stopped' : e.stage === 'complete' ? 'verified' : 'neutral';
  const facts: Item[] = [{ id: 'stage', label: 'Stage', tag: { label: stageWord(e.stage), tone } }];
  if (e.finding.trim() !== '') facts.push(fact('finding', 'What is happening', e.finding));
  facts.push(fact('critical', 'Critical production', yesNo(e.critical_production)), fact('p1', 'P1', yesNo(e.p1)));
  out.push({ key: 'header', kind: 'facts', items: facts });
  const track = trackItems(e.stage);
  if (track.length > 0) out.push({ key: 'track', kind: 'checklist', title: 'Steps', items: track });

  if (isRefused(e)) {
    const refusal = e.decisions.find((d) => d.verdict === 'reject');
    out.push({
      key: 'refused',
      kind: 'text',
      title: 'Refused',
      items: [text('refused', refusal ? `${roleWords(refusal)} refused the preauthorisation.` : 'The preauthorisation was refused.')],
    });
    return out;
  }

  if (e.stage === 'preauthorization' || e.stage === 'implementation') {
    const items: Item[] = e.decisions.map((d) => text(`decision-${d.id}`, `${roleWords(d)} · ${verdictWord(d.verdict)}`));
    const by = newest(e.authorization_history);
    items.push(text('authorised', by ? `Authorised by ${by.by} · ${formatDayTime(by.at)}` : 'Not authorised yet'));
    out.push({
      key: 'authorisation',
      kind: 'text',
      title: 'Authorisation',
      items,
    });
  }

  if (e.outcome_id !== null) {
    const by = newest(e.outcome_history);
    const items = [text('recorded', by ? `Recorded by ${by.by} · ${formatDayTime(by.at)}` : 'Recorded')];
    out.push({ key: 'outcome', kind: 'text', title: 'Outcome', items });
    const impact = impactSection(e);
    if (impact) out.push(impact);
  }

  if (offers(e, 'record_review'))
    out.push({
      key: 'review-note',
      kind: 'text',
      items: [text('review-note', 'This isn’t the retrospective. Confirm what was recorded and attach proof.')],
    });

  if (e.stage === 'report' || e.stage === 'complete') {
    const items: Item[] = [
      text('drafted', e.document_version_id === null ? 'The report isn’t drafted yet.' : `Report drafted (version ${e.document_version_id})`),
      text('verdicts', e.review_verdicts.length === 0 ? (e.stage === 'complete' || e.receipt_ids.length > 0 ? 'Approved' : 'Not reviewed yet') : e.review_verdicts.map(verdictWord).join(', ')),
      text('receipts', e.receipt_ids.length === 0 ? 'No receipt yet' : `${e.receipt_ids.length} delivery ${e.receipt_ids.length === 1 ? 'receipt' : 'receipts'} recorded`),
    ];
    if (e.stage === 'complete') items.push(text('closed', 'The emergency is closed'));
    out.push({ key: 'report', kind: 'text', title: 'Report', items });
  }
  return out;
}

// ---- forms ----
export type RecordForm = {
  proof: string;
  note: string;
  when: string;
  customers: string;
  side: string;
};
export const emptyRecord = (): RecordForm => ({
  proof: '',
  note: '',
  when: '',
  customers: '',
  side: '',
});
export type RecordErrors = Partial<Record<'proof' | 'note' | 'when' | 'customers', string>>;

/** The problems with the record form; empty means it may be sent. `now` is a millisecond clock (a test passes its own). */
export function recordErrors(f: RecordForm, now: number): RecordErrors {
  const out: RecordErrors = {};
  if (f.note.trim() === '') out.note = TEXT.noNote;
  else if (f.note.trim().length > NOTE_LIMIT) out.note = `Keep the note to ${NOTE_LIMIT} characters.`;
  const when = f.when === '' ? NaN : Date.parse(f.when);
  if (f.when === '' || Number.isNaN(when)) out.when = 'Say when it was implemented';
  else if (when > now) out.when = 'It can’t be in the future';
  const c = f.customers.trim();
  if (c !== '' && (!/^\d+$/.test(c) || Number(c) > MAX_CUSTOMERS)) out.customers = 'Use a whole number from 0 to 2147483647';
  return out;
}
/** The body inputs: a blank impact field is null (unknown), never 0 or "none". */
export function recordInputs(f: RecordForm): Record<string, unknown> {
  const c = f.customers.trim();
  const s = f.side.trim();
  return {
    ...(f.proof ? { evidence_id: Number(f.proof) } : {}),
    note: f.note.trim(),
    implemented_at: new Date(f.when).toISOString(),
    customers_affected: c === '' ? null : Number(c),
    side_effects: s === '' ? null : s,
  };
}

export const RETRO_ROLES = ['Product', 'Engineering Lead'] as const;
export type RetroVerdict = 'approve' | 'return';
export const RETRO_BUTTON: Record<RetroVerdict, string> = {
  approve: 'Accept as handled',
  return: 'Needs follow-up work',
};
export const noteError = (note: string) => (note.trim() === '' ? TEXT.noNote : note.trim().length > NOTE_LIMIT ? `Keep the note to ${NOTE_LIMIT} characters.` : null);
export const retroInputs = (role: string, verdict: RetroVerdict, proof: string, note: string) => ({ role, verdict, ...(proof ? { evidence_id: Number(proof) } : {}), note: note.trim() });

export const preauthInputs = (role: string, authorityRole: string, verdict: ReportVerdict, proof: string, note: string) => ({
  role,
  authority_role: authorityRole,
  verdict,
  ...(proof ? { evidence_id: Number(proof) } : {}),
  note: note.trim(),
});

export type ReportVerdict = 'approve' | 'return' | 'reject';
export const REPORT_BUTTON: Record<ReportVerdict, string> = {
  approve: 'Approve report',
  return: 'Return report',
  reject: 'Refuse report',
};
/** Return and refuse need a note; approve may send an empty one. */
export const reportNoteHeld = (verdict: ReportVerdict, note: string): string | null =>
  verdict !== 'approve' && note.trim() === '' ? TEXT.noNote : note.trim().length > NOTE_LIMIT ? `Keep the note to ${NOTE_LIMIT} characters.` : null;
/** The report review form is drawn at stage report with a drafted version; the server's 403 is the gate (no "can review" flag on the read). */
export const canReviewReport = (e: Emergency) => e.stage === 'report' && e.document_version_id !== null;

export type FollowupForm = {
  reference: string;
  category: string;
  module: string;
  description: string;
  note: string;
  proof: string;
};
export const emptyFollowup = (): FollowupForm => ({
  reference: '',
  category: '',
  module: '',
  description: '',
  note: '',
  proof: '',
});
export type FollowupErrors = Partial<Record<keyof FollowupForm, string>>;
export function followupErrors(f: FollowupForm): FollowupErrors {
  const out: FollowupErrors = {};
  const req = (k: 'reference' | 'module' | 'description' | 'note', limit: number, label: string) => {
    if (f[k].trim() === '') out[k] = `Add ${label}`;
    else if (f[k].trim().length > limit) out[k] = `Keep it to ${limit} characters.`;
  };
  req('reference', FOLLOWUP_SHORT, 'a reference');
  req('module', FOLLOWUP_SHORT, 'a module');
  req('description', NOTE_LIMIT, 'a description');
  req('note', NOTE_LIMIT, 'a note');
  if (f.category !== 'Normal' && f.category !== 'Standard') out.category = 'Choose a category';
  if (f.proof === '') out.proof = 'Choose the proof';
  return out;
}
export const followupInputs = (f: FollowupForm) => ({
  reference: f.reference.trim(),
  category: f.category,
  module: f.module.trim(),
  description: f.description.trim(),
  note: f.note.trim(),
  evidence_id: Number(f.proof),
});

/** The write descriptors from the read, each carrying the read's own revisions and profile. A missing token disables the write. */
export function emergencyCommands(r: Readback, ctx: Pick<LineContext, 'workId' | 'revision' | 'caseId'>): CommandDescriptor[] {
  const e = r.emergency;
  const route = `/api/v1/work/${ctx.workId}`;
  const tokens = {
    expected_revision: e.expected_revision ?? null,
    case_revision: e.case_revision ?? null,
  };
  const noToken = e.expected_revision == null || e.case_revision == null || ctx.revision === null ? { disabledReason: TEXT.noToken } : {};
  const own = `${route}/emergency`;
  const fixed = { profile_id: e.profile_id };
  const emergency = (id: string, label: string) =>
    makeCommand({
      id,
      label,
      url: own,
      tokens,
      fixed,
      successStatuses: [201],
      ...noToken,
    });
  const noVersion = e.document_version_id === null ? { disabledReason: TEXT.noVersion } : {};
  const list = r.followups.kind === 'ok' ? r.followups.data : null;
  return [
    emergency(IDS.preauth, 'Record preauthorisation decision'),
    emergency(IDS.authorize, 'Authorise the change'),
    emergency(IDS.capture, 'Record outcome'),
    emergency(IDS.review, 'Confirm outcome'),
    emergency(IDS.decide, 'Record decision'),
    emergency(IDS.reconcile, 'Check the result'),
    makeCommand({
      id: IDS.report,
      label: 'Review the report',
      url: `${route}/reviews`,
      tokens,
      action: null,
      fixed: { kind: 'document', version_id: e.document_version_id },
      successStatuses: [200],
      ...noVersion,
      ...noToken,
    }),
    makeCommand({
      id: IDS.followup,
      label: 'Add follow-up change',
      url: e.outcome_id === null ? own : `/api/v1/projects/${ctx.caseId}/emergency-outcomes/${e.outcome_id}/followups`,
      tokens: { revision: list?.revision ?? null },
      successStatuses: [201],
      ...(list === null || e.outcome_id === null ? { disabledReason: TEXT.noToken } : {}),
    }),
  ];
}

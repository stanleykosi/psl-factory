// F-142: a refused start (`{code, message, next?}`) in our own words, with the one thing the person can do about it.
// A code with a sentence here never shows the server's message; a code with none keeps the existing wording. `next` is
// the server's: this file only says it in words and never invents a link the server did not give.
import type { components } from '@/api/live-schema';

export type RefusalNext = NonNullable<components['schemas']['Error']['next']>;

export const REFUSAL_SENTENCES: Record<string, string> = {
  rfp_intake_missing: 'This project has no received RFP logged yet. Log the received RFP first.',
  engagement_missing: 'This project needs its initial engagement captured first.',
  plan_not_agreed: 'This project’s plan isn’t agreed yet. Finish Planning first, then request changes.',
  existing_work: 'You already started this. Open it to carry on.',
  other_initiator: 'Someone else already started this.',
  idempotency_conflict: 'This start was already used. Refresh the page and try again.',
  existing_work_changed: 'The work already started has different sources. Open it to review what changed.',
  stale_version: 'This project changed since you opened it.',
  planning_packet_stale: 'The planning packet is out of date. Bring it up to date first.',
  engagement_source_missing: 'This project needs its engagement, assignment and registration recorded together first.',
  meeting_exists: 'A meeting with this reference already exists. Choose it from the list, or use another reference.',
  meeting_reference_mismatch: 'That reference doesn’t match the meeting you chose.',
  meeting_version_unknown: 'Choose a meeting version from this project.',
  meeting_version_stale: 'There is a newer version of this meeting. Choose the current one.',
  commercial_intake_stale: 'The commercial intake has changed. Choose the current one.',
  commercial_intake_invalid: 'That commercial intake can’t be used here. Choose another.',
  reference_invalid: 'Use letters, numbers, dot, dash, colon or underscore. No spaces.',
  bu_inputs_invalid: 'These inputs don’t match what this kind of run accepts. Check them and try again.',
  leadership_selection_not_allowed: 'Leadership reports use all PSL projects automatically. Remove your selection.',
  schedule_evidence_invalid: 'That schedule evidence can’t be used. Choose another file.',
  storage_unavailable: 'File storage isn’t available right now. Try again shortly.',
  setup_required: 'This needs setting up first. Ask the process owner.',
  action_unavailable: 'This isn’t available to you right now.',
};

/** What a refused start draws: the sentence and, when the server named one, the next step. */
export type Refusal = { code: string; sentence: string; next: RefusalNext | null };

const isNext = (value: unknown): value is RefusalNext => {
  if (typeof value !== 'object' || value === null) return false;
  const v = value as Record<string, unknown>;
  switch (v.action) {
    case 'start_line':
      return typeof v.line === 'string' && typeof v.case_id === 'string';
    case 'open_work':
      return typeof v.work_id === 'number' && Number.isSafeInteger(v.work_id) && v.work_id > 0;
    case 'ask_person':
      return (v.name === null || typeof v.name === 'string') && (v.role === null || typeof v.role === 'string');
    case 'open_project':
      return typeof v.case_id === 'string';
    default:
      return false;
  }
};

/** The refusal in our words, or null when the code has no sentence (the caller keeps its own wording). 403s are never passed here. */
export function refusalOf(body: unknown): Refusal | null {
  if (typeof body !== 'object' || body === null) return null;
  const { code, next, message } = body as { code?: unknown; next?: unknown; message?: unknown };
  if (typeof code !== 'string' || !Object.hasOwn(REFUSAL_SENTENCES, code)) return null;
  // A refusal the server explains in its own plain words ("This project has no won bid yet.") shows that reason; the fixed
  // sentence is only for one that gives none. Permission refusals (403) never reach here.
  const reason = code === 'action_unavailable' && typeof message === 'string' && message.trim() ? message.trim() : null;
  return { code, sentence: reason ?? REFUSAL_SENTENCES[code], next: isNext(next) ? next : null };
}

/** `ask_person` has no link: it says who can act. */
export function askPersonText(next: Extract<RefusalNext, { action: 'ask_person' }>): string {
  if (next.name === null) return 'Only the person who started it can continue it.';
  return next.role ? `Only ${next.name} (${next.role}) can start this.` : `Only ${next.name} can start this.`;
}

/** The link's words for each earlier step; a line with no entry reads "Start the earlier step". */
const EARLIER: Record<string, string> = {
  'received-bid': 'Log the received RFP',
  'engagement/v1': 'Capture the initial engagement',
};

export function startLineLabel(line: string, projectTitle: string | null): string {
  // The received-bid form opens a new workspace; it cannot attach to this project, so the link never names it.
  if (line === 'received-bid') return EARLIER[line];
  const words = EARLIER[line] ?? 'Start the earlier step';
  return projectTitle ? `${words} for ${projectTitle}` : words;
}

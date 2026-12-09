// "Record an issue" (F-137) on the live Registers tab: the limits the contract states, the response check for
// GET /projects/{case_id}/issues, the form's checks and the POST body. Pure functions only; no severity list, owner rule or
// required field is invented here: the owners and proofs are the ones the read serves.
import type { operations } from '@/api/live-schema';

type ReadOperation = operations['issues_register'];
export type IssuesRead = ReadOperation['responses'][200]['content']['application/json'];
export type RegisterIssue = IssuesRead['issues'][number];
export type RecordBody = NonNullable<operations['issues_capture']['requestBody']>['content']['application/json'];

/** The contract's limits (maxLength), shown as counts and checked before sending. */
export const LIMITS = {
  title: 240,
  kind: 100,
  module: 120,
  description: 4000,
  assigned_engineer: 240,
  jira_ticket: 240,
  next_action: 1000,
  note: 4000,
} as const;
/** Standard PSL issue tracker types (Bug, Enhancement, Feedback); custom kinds remain accepted. */
export const PSL_ISSUE_TYPES = ['Bug', 'Enhancement', 'Feedback'] as const;
/** The Kind control's value for "Other…" (the person then writes the kind). */
export const KIND_OTHER = '__other';
/** Engineers are chosen from the project's people who can own issues; the register keeps them as one text, names joined by " / ". */
export const ENGINEER_SEPARATOR = ' / ';
export const engineersOf = (text: string | undefined) => (text ?? '').split('/').map((n) => n.trim()).filter(Boolean);
/** The contract's severity enum, in its order; severity may also be left unset (null). */
export const SEVERITIES = ['Critical', 'High', 'Medium', 'Low'] as const;

/** Today as the person's own calendar day (YYYY-MM-DD): the date a new issue opens on unless they change it. */
export function todayIso(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export type Draft = {
  title: string;
  kind: string;
  /** True when "Other…" was chosen: `kind` is then the person's own short text. */
  kind_other?: boolean;
  module?: string;
  description?: string;
  assigned_engineer?: string;
  date_opened?: string;
  jira_ticket?: string;
  screenshot_id?: number | null;
  owner: string | undefined;
  next_action: string;
  evidence: string | undefined;
  note: string;
  severity: string | undefined;
};
export const EMPTY_DRAFT: Draft = {
  title: '',
  kind: '',
  kind_other: false,
  module: '',
  description: '',
  assigned_engineer: '',
  date_opened: todayIso(),
  jira_ticket: '',
  screenshot_id: null,
  owner: undefined,
  next_action: '',
  evidence: undefined,
  note: '',
  severity: undefined,
};

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);
const isId = (value: unknown) => Number.isInteger(value) && (value as number) >= 1;

/** A 200 that is not the issues read (a revision, issues, owners and proofs) is a load failure. */
export function isIssuesRead(body: unknown): body is IssuesRead {
  return (
    isObject(body) &&
    isId(body.case_revision) &&
    Array.isArray(body.issues) &&
    body.issues.every((i) => isObject(i) && isId(i.id) && typeof i.reference === 'string' && typeof i.title === 'string' && typeof i.status === 'string') &&
    Array.isArray(body.owners) &&
    body.owners.every((o) => isObject(o) && isId(o.id) && typeof o.name === 'string') &&
    Array.isArray(body.proofs) &&
    body.proofs.every((p) => isObject(p) && isId(p.id) && isId(p.version) && typeof p.kind === 'string')
  );
}

/** A 201 that names the new issue. */
export const isCaptured = (body: unknown): body is { issue_id: number; state_id: number; case_revision: number } => isObject(body) && isId(body.issue_id) && isId(body.state_id) && isId(body.case_revision);

/** The proof as the person reads it: its kind as served and its version. */
export const proofLabel = (proof: { id: number; version: number; kind: string }) => `${proof.kind.replace(/_/g, ' ')} · version ${proof.version} · no. ${proof.id}`;

const TEXT: { name: 'title' | 'kind' | 'next_action' | 'note'; label: string }[] = [
  { name: 'title', label: 'a title' },
  { name: 'kind', label: 'a kind' },
  { name: 'next_action', label: 'the next action' },
  { name: 'note', label: 'a note' },
];

const OPTIONAL_TEXT: { name: 'module' | 'description' | 'assigned_engineer' | 'jira_ticket' }[] = [
  { name: 'module' },
  { name: 'description' },
  { name: 'assigned_engineer' },
  { name: 'jira_ticket' },
];

/** What is missing or too long, by control name, in the order drawn. */
export function problemsOf(draft: Draft): Record<string, string> {
  const out: Record<string, string> = {};
  for (const { name, label } of TEXT) {
    const value = draft[name].trim();
    if (!value) out[name] = `Add ${label} to continue.`;
    else if (value.length > LIMITS[name]) out[name] = `Use ${LIMITS[name]} characters or fewer.`;
  }
  for (const { name } of OPTIONAL_TEXT) {
    const value = (draft[name] ?? '').trim();
    if (value.length > LIMITS[name]) out[name] = `Use ${LIMITS[name]} characters or fewer.`;
  }
  if (draft.date_opened && draft.date_opened > todayIso()) out.date_opened = 'The date opened can’t be in the future.';
  if (!draft.owner) out.owner = 'Choose the responsible owner to continue.';
  if (!draft.evidence) out.evidence = 'Choose the evidence to continue.';
  return out;
}

/** The POST body; the owner and proof ids are the chosen served ones. Optional PSL template fields are sent when filled. */
export function bodyOf(draft: Draft, caseRevision: number): RecordBody {
  const base: RecordBody = {
    case_revision: caseRevision,
    title: draft.title.trim(),
    kind: draft.kind.trim(),
    owner_id: Number.parseInt(draft.owner ?? '', 10),
    next_action: draft.next_action.trim(),
    evidence_id: Number.parseInt(draft.evidence ?? '', 10),
    note: draft.note.trim(),
    severity: (SEVERITIES as readonly string[]).includes(draft.severity ?? '') ? (draft.severity as (typeof SEVERITIES)[number]) : null,
    external_links: [],
  };
  const moduleName = (draft.module ?? '').trim();
  const description = (draft.description ?? '').trim();
  const assignedEngineer = (draft.assigned_engineer ?? '').trim();
  const dateOpened = (draft.date_opened ?? '').trim();
  const jiraTicket = (draft.jira_ticket ?? '').trim();
  if (moduleName) base.module = moduleName;
  if (description) base.description = description;
  if (assignedEngineer) base.assigned_engineer = assignedEngineer;
  if (dateOpened) base.date_opened = dateOpened;
  if (jiraTicket) base.jira_ticket = jiraTicket;
  if (draft.screenshot_id) base.screenshot_id = draft.screenshot_id;
  return base;
}

/** The server's field names to the controls that draw them. */
export const CONTROL: Record<string, string> = {
  title: 'title',
  kind: 'kind',
  module: 'module',
  description: 'description',
  assigned_engineer: 'assigned_engineer',
  date_opened: 'date_opened',
  jira_ticket: 'jira_ticket',
  screenshot_id: 'screenshot',
  owner_id: 'owner',
  next_action: 'next_action',
  evidence_id: 'evidence',
  note: 'note',
  severity: 'severity',
};

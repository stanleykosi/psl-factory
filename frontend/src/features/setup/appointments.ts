// "Who does what": who holds each business role on a workspace's decisions, in plain words. Pure; the view draws and sends them.
import type { AppointmentBody, AppointmentsRead } from './api';
import { startOfDay } from './delegation';

export type Role = AppointmentBody['assignments'][number]['role'];
export type Row = { userId: number; role: Role; origin: 'current' | 'added' };

/** The roles the server accepts, the ones PSL names most often first. */
export const ROLES: readonly Role[] = [
  'PM', 'PMO Lead', 'Head of PMO', 'CEO', 'Finance', 'Engineering Lead', 'Product Owner', 'Client',
  'CTO', 'PMO', 'Product', 'Engineering', 'Security Manager', 'Security Lead', 'QA', 'Legal', 'HR', 'Data', 'Support', 'Reconciliation',
  'Process User', 'Automation Team', 'BaaS',
];
const KNOWN = new Set<string>(ROLES);

export const NOT_LISTED = 'Person not listed';
export const DRAFT_SAVED = 'Saved as a draft. It does not take effect until it has been reviewed and put in force in Rules.';
export const ONE_ROLE = 'One role per person here. A person with two roles needs the owner’s dual-role window, which is not set on this screen.';
export const WINDOW_NOTE = 'A person on this list has a dual-role window the owner set. This screen cannot carry that window into a new draft, so it cannot be changed here yet.';

/** The appointments the server returned as rows, one per person and role. A role this screen does not know is dropped, never guessed. */
export function currentRows(read: AppointmentsRead): Row[] {
  return read.appointments.flatMap((a) => a.roles.filter((r): r is Role => KNOWN.has(r)).map((role) => ({ userId: a.user_id, role, origin: 'current' as const })));
}

/** True when a current person holds a role bundle with an owner window; rewriting them as single roles would lose it. */
export const hasOwnerWindow = (read: AppointmentsRead) => read.appointments.some((a) => a.eligibility === 'explicit_current' || a.eligibility === 'eligibility_window_not_current');

export const nameOf = (people: { id: number; label: string }[], userId: number) => people.find((p) => p.id === userId)?.label ?? NOT_LISTED;

/** Group by role, in the order of ROLES. */
export function byRole(rows: Row[]): { role: Role; rows: Row[] }[] {
  return ROLES.map((role) => ({ role, rows: rows.filter((r) => r.role === role) })).filter((g) => g.rows.length > 0);
}

/** An add that would give a person a second role, or repeat a role they hold. */
export function addProblem(rows: Row[], userId: number, role: Role): string | null {
  return rows.some((r) => r.userId === userId) ? ONE_ROLE : rows.some((r) => r.role === role && r.userId === userId) ? 'They already hold this role.' : null;
}

/** The whole list as the draft carries it. `effective` is a day (Lagos), the start of it. */
export function draftBody(rows: Row[], held: { revision: number; latest: number | null; evidence: number; effective: string }): AppointmentBody {
  return {
    case_revision: held.revision,
    latest_id: held.latest,
    assignments: rows.map((r) => ({ user_id: r.userId, role: r.role })),
    evidence_id: held.evidence,
    effective_from: startOfDay(held.effective),
  };
}

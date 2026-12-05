// "Who does what": who holds each business role on a workspace's decisions, in plain words. Pure; the view draws and sends them.
import type { AppointmentBody, AppointmentsRead } from './api';
import { endOfDay, startOfDay } from './delegation';
import { lagosToday } from './format';

export type Role = AppointmentBody['assignments'][number]['role'];
export type Row = { userId: number; role: Role; origin: 'current' | 'added' };

/** The roles the server accepts, the ones PSL names most often first. */
export const ROLES: readonly Role[] = [
  'PM', 'PMO Lead', 'Head of PMO', 'CEO', 'Finance', 'Engineering Lead', 'Product Owner', 'Client',
  'CTO', 'PMO', 'Product', 'Engineering', 'Security Manager', 'Security Lead', 'QA', 'Legal', 'HR', 'Data', 'Support', 'Reconciliation',
  'Process User', 'Automation Team', 'BaaS',
];
const KNOWN = new Set<string>(ROLES);
/** 4 Dec 2026: PSL treats PMO Lead and Head of PMO as one role. It is offered once and choosing it names both. */
export const OFFERED: readonly Role[] = ROLES.filter((r) => r !== 'PMO Lead');
export const PMO_HEAD = 'Head of PMO (PMO Lead)';
const LABELS: Partial<Record<string, string>> = { 'Head of PMO': PMO_HEAD, 'PMO Lead': PMO_HEAD };
export const roleLabel = (role: string) => LABELS[role] ?? role;
/** The roles one choice in the picker names. */
export const rolesFor = (role: Role): Role[] => (role === 'Head of PMO' || role === 'PMO Lead' ? ['PMO Lead', 'Head of PMO'] : [role]);

export const NOT_LISTED = 'Person not listed';
export const DRAFT_SAVED = 'Saved as a draft. It does not take effect until it has been reviewed and put in force in Rules.';
export const COMBINED_NOTE = 'The platform needs an end date, so combined roles are reviewed again then.';
export const NOT_CURRENT = 'This combined-role window is not current, so they cannot act in these roles until it is renewed.';

/** The window a person holding two or more roles carries. Dates are Lagos days; `sent` keeps the exact stored times until a date is edited. */
export type Window = { from: string; until: string; sent?: { from: string; until: string } };
export type Windows = Record<number, Window>;
/** Rows that come from a staff role ("person-role"); they are shown read-only and never sent. */
export const staffKeys = (read: AppointmentsRead) => new Set((read.from_staff ?? []).map((r) => `${r.user_id}-${r.role}`));

/** The exceptions the server returned as rows, one per person and role: every appointment a staff role does not give.
 * A role this screen does not know is dropped, never guessed. */
export function currentRows(read: AppointmentsRead): Row[] {
  const automatic = staffKeys(read);
  return read.appointments.flatMap((a) => a.roles.filter((r): r is Role => KNOWN.has(r) && !automatic.has(`${a.user_id}-${r}`)).map((role) => ({ userId: a.user_id, role, origin: 'current' as const })));
}

/** The automatic rows, one per person and role, Head of PMO and PMO Lead shown once. */
export function staffRows(read: AppointmentsRead): { userId: number; name: string; role: string; staffRole: string }[] {
  const out: { userId: number; name: string; role: string; staffRole: string }[] = [];
  for (const r of read.from_staff ?? []) {
    const role = roleLabel(r.role);
    if (!out.some((o) => o.userId === r.user_id && o.role === role)) out.push({ userId: r.user_id, name: r.name, role, staffRole: r.staff_role });
  }
  return out;
}

/** The window of each person who holds a role bundle on explicit eligibility, as the server stores it. */
export function currentWindows(read: AppointmentsRead): Windows {
  const out: Windows = {};
  for (const a of read.appointments) {
    if (a.valid_from && a.valid_until) out[a.user_id] = { from: lagosToday(new Date(a.valid_from)), until: lagosToday(new Date(a.valid_until)), sent: { from: a.valid_from, until: a.valid_until } };
  }
  return out;
}

/** A new window: from today for one year (Lagos). */
export function defaultWindow(now = new Date()): Window {
  const from = lagosToday(now);
  const [y, m, d] = from.split('-').map(Number);
  const leapDay = m === 2 && d === 29;
  return { from, until: `${y + 1}-${String(m).padStart(2, '0')}-${String(leapDay ? 28 : d).padStart(2, '0')}` };
}

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Africa/Lagos', day: 'numeric', month: 'short', year: 'numeric' });
/** "4 Dec 2027" from a Lagos day. */
export const dayText = (iso: string) => DAY.format(new Date(`${iso}T12:00:00+01:00`));

/** People holding two or more roles, in the order they first appear, with their roles in list order. */
export function combined(rows: Row[]): { userId: number; roles: Role[] }[] {
  const out: { userId: number; roles: Role[] }[] = [];
  for (const r of rows) {
    const found = out.find((o) => o.userId === r.userId);
    if (found) found.roles.push(r.role);
    else out.push({ userId: r.userId, roles: [r.role] });
  }
  return out.filter((o) => o.roles.length > 1);
}

/** Why a window cannot be sent, or null. */
export function windowProblem(w: Window | undefined): string | null {
  if (!w || !w.from || !w.until) return 'Choose both dates.';
  return w.until <= w.from ? 'Until must be after From.' : null;
}

export const nameOf = (people: { id: number; label: string }[], userId: number) => people.find((p) => p.id === userId)?.label ?? NOT_LISTED;

/** Group by role, in the order of the picker; PMO Lead rows sit with Head of PMO under one heading. */
export function byRole(rows: Row[]): { role: Role; rows: Row[] }[] {
  return OFFERED.map((role) => ({ role, rows: rows.filter((r) => rolesFor(r.role).includes(role)) })).filter((g) => g.rows.length > 0);
}

/** One entry per person in a group (Head of PMO and PMO Lead are one person-choice). */
export const peopleIn = (group: { rows: Row[] }) => group.rows.filter((r, i) => group.rows.findIndex((x) => x.userId === r.userId) === i);

/** An add that repeats a role the person already holds. */
export const addProblem = (rows: Row[], userId: number, role: Role): string | null =>
  rolesFor(role).every((each) => rows.some((r) => r.role === each && r.userId === userId)) ? 'They already hold this role.' : null;

/** The whole list as the draft carries it. `effective` is a day (Lagos), the start of it. A person with two or more roles is sent with one identical window on every row; anyone else as a single role. */
export function draftBody(rows: Row[], held: { revision: number; latest: number | null; evidence: number; effective: string }, windows: Windows = {}): AppointmentBody {
  const bundles = new Map(combined(rows).map((c) => [c.userId, [...c.roles].sort()]));
  return {
    case_revision: held.revision,
    latest_id: held.latest,
    assignments: rows.map((r) => {
      const roles = bundles.get(r.userId);
      const w = windows[r.userId];
      if (!roles || !w) return { user_id: r.userId, role: r.role };
      return { user_id: r.userId, role: r.role, eligibility: { roles, valid_from: w.sent?.from ?? startOfDay(w.from), valid_until: w.sent?.until ?? endOfDay(w.until) } };
    }),
    evidence_id: held.evidence,
    effective_from: startOfDay(held.effective),
  };
}

'use client';

// SCR-04-*-weekly: the project (the shell's) and nothing else. The server derives the week, the template and the work's name. `background` is not sent.
import type { WeeklyBody } from '../types';
import type { LineForm } from './index';

export const WEEKLY_KEY = 'pmo-weekly-report/v1';

/** An explicit-offset instant for a local day (the leadership report still sends its period this way). */
export function localMidnight(day: string, plusDays = 0): string {
  const [y, m, d] = day.split('-').map((part) => Number.parseInt(part, 10));
  const at = new Date(y, m - 1, d + plusDays);
  const two = (n: number) => String(Math.abs(n)).padStart(2, '0');
  const offset = -at.getTimezoneOffset();
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}T00:00:00${offset < 0 ? '-' : '+'}${two(Math.trunc(offset / 60))}:${two(offset % 60)}`;
}

/** 9 Dec 2026 (line 10): nothing is typed. The week is the last whole Monday-to-Sunday week, the template is the project's own and
 *  the work's name comes from the week, all decided by the server; Tola writes the report from the project's records. */
function WeeklyFields() {
  return (
    <p className="wr-line">
      Tola writes this week’s report from the project’s meetings, actions, milestones, issues and changes. The PMO Lead reviews it before it goes to the client.
    </p>
  );
}

/** The server's field names for this line's body, by control (the spec's table); a name not here is drawn as its own box. */
const TARGETS: Record<string, string> = {
  case_id: 'project',
  case_revision: 'project',
  line: 'general',
  idempotency_key: 'general',
  reference: 'reference',
  'intake.inputs.start_at': 'week',
  'intake.inputs.end_at': 'week',
  'intake.inputs': 'week',
  start_at: 'week',
  end_at: 'week',
  template_id: 'general',
  content_id: 'general',
};

export const weeklyReport: LineForm = {
  key: WEEKLY_KEY,
  startLabel: 'Start report',
  drawerTitle: 'Weekly client report',
  Form: WeeklyFields,
  missing() {
    return [];
  },
  buildBody(_values, ctx): WeeklyBody {
    return {
      line: WEEKLY_KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: { inputs: {} },
    };
  },
  target: (name) => TARGETS[name],
};

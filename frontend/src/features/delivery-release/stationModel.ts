// 10 Dec 2026 (L13 boards): what the release station pages draw, from the same reads as releaseModel.ts. Presentation only: which checks are
// Ready and who may decide come from the reads, never from a rule here. A value the reads do not give is not guessed.
import { statusWords, type Readback, type Register } from './releaseModel';

export type Station = 'progress' | 'decision' | 'release';

/** The station on screen when the work page does not say (its tracking read is not in): the first step that is not done. */
export function stationOf(rb: Pick<Readback, 'register' | 'exit'>): Station {
  const { register: r, exit: e } = rb;
  if (r.release !== null || r.readiness_ids.length > 0 || e.latest_decision?.verdict === 'approve') return 'release';
  if (e.verdicts.length > 0) return 'decision';
  return 'progress';
}

export type ReleaseCheck = { key: string; title: string; owner: string; ready: boolean; found: string; why: string; records: number };
export type CheckGroup = { name: string; checks: ReleaseCheck[] };

// The readiness checks are the project's Planning and Execution checks that come before the release: the release itself and the go-live report
// are what this line records, and Initiation and Closure are other phases' work.
const READINESS_PHASES = ['Planning', 'Execution'];
const AFTER_RELEASE = ['release', 'go_live'];

const FOUND: Record<string, string> = {
  stale_scope: 'The record on file is not for the current scope',
  restricted_or_authority_changed: 'Who may confirm this has changed, so the record no longer counts',
  unknown_or_stale: 'No current record on file',
  unknown: 'Not checked yet',
};

/** What Tola found for one check, in plain words, from the check's status and the records behind it. */
function foundWords(status: string, records: number): string {
  if (status === 'current') return records > 0 ? `${records} ${records === 1 ? 'record' : 'records'} on file, current` : 'Current';
  return FOUND[status] ?? `Status: ${statusWords(status).text.toLowerCase()}`;
}

/** The readiness checks in their groups. Ready is only a check whose records are current; every other status is Missing, never Ready. */
export function checkGroups(r: Register): CheckGroup[] {
  if (!r.current_scope) return [];
  return r.phases
    .filter((phase) => READINESS_PHASES.includes(phase.name))
    .map((phase) => ({
      name: phase.name,
      checks: phase.checks
        .filter((c) => !AFTER_RELEASE.includes(c.key))
        .map((c): ReleaseCheck => {
          const ready = c.status === 'current';
          const n = c.records.length;
          return {
            key: c.key,
            title: c.title,
            owner: c.authority,
            ready,
            found: foundWords(c.status, n),
            why: ready
              ? `${c.authority} has a current record for this (${n === 1 ? '1 record' : `${n} records`}), so Tola marks it Ready.`
              : `There is no current record from ${c.authority} for this, so Tola marks it Missing until there is.`,
            records: n,
          };
        }),
    }))
    .filter((g) => g.checks.length > 0);
}

/** Who still owes evidence: each owner with the checks still Missing, in the order the checks come. */
export function owedBy(groups: CheckGroup[]): { owner: string; titles: string[] }[] {
  const owed = new Map<string, string[]>();
  for (const check of groups.flatMap((g) => g.checks)) if (!check.ready) owed.set(check.owner, [...(owed.get(check.owner) ?? []), check.title]);
  return [...owed].map(([owner, titles]) => ({ owner, titles }));
}

/** A date-time-local value as the ISO time the server reads, or null when it is not a time. */
export const isoOf = (value: string): string | null => {
  const at = new Date(value);
  return value && !Number.isNaN(at.getTime()) ? at.toISOString() : null;
};

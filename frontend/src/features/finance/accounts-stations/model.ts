// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's three stations on the existing accounting read, pure. Line up (Chidi's
// mapping, and its working state), Review (the Finance reviewer's decision) and Publish (the factory's sending and receipt check). Nothing
// here says who may act (the read's flags do); an unknown value reads "Not known yet" or "Not recorded", never 0, and a missing report line
// reads "Not matched".
import { accountingBoard } from '@/features/accounts-intake/publishModel';
import type { Readback } from '@/features/accounts-intake/accountingAdapter';
import type { MappingRow } from '@/features/accounts-intake/model';
import type { AgentStep } from '@/components';

export type Station = 'lineup' | 'review' | 'verify';
export const STATIONS: Station[] = ['lineup', 'review', 'verify'];
export const NOT_YET = 'Not known yet';
export const NOT_MATCHED = 'Not matched';

export const VERDICT_WORDS = { approve: 'Approve', return: 'Send back', reject: 'Reject' } as const;

/** The station the reader lands on: the one the read is at. */
export function stationOf(r: Readback): Station {
  const board = accountingBoard(r.work);
  if (board === 'reviews') return 'review';
  if (board === 'publishing' || board === 'uncertain' || board === 'verified' || board === 'drafting') return 'verify';
  return 'lineup';
}

/** Chidi has not finished lining the accounts up: no mapping and no review has been opened. */
export const lining = (r: Readback): boolean => r.work.mapping_id === null && r.work.tasks.length === 0 && r.work.review_stations.length === 0;

/** The working state's step list, from what the read really carries (no counts are served, so none is drawn). */
export function lineupSteps(r: Readback): AgentStep[] {
  const w = r.work;
  const flags = [w.source_id !== null, w.mapping_id !== null, w.mapping_id !== null, w.tasks.length > 0 || w.review_stations.length > 0];
  const words = ['Picking the trial balance', 'Picking the approved mapping', 'Matching every account to a report line', 'Opening the review for the Finance reviewer'];
  const at = flags.findIndex((f) => !f);
  return words.map((text, i) => ({ text, status: flags[i] ? 'done' : i === at ? 'now' : 'next' }));
}

/** Matched and not matched, from the rows read (a page of at most 100 rows: `more` says there are others, so the counts are "at least"). */
export function matchOf(rows: MappingRow[]) {
  const unmatched = rows.filter((x) => x.report_line === null || x.report_line.trim() === '');
  return { total: rows.length, matched: rows.length - unmatched.length, unmatched };
}

/** The task the receipt's one action belongs to: the first the reader can claim or decide. */
export function firstTask(r: Readback) {
  return r.work.tasks.find((t) => t.can_decide) ?? r.work.tasks.find((t) => t.can_claim) ?? null;
}

/** Parts reviewed: approved subjects over all subjects. */
export function partsOf(r: Readback) {
  const subjects = r.work.review_stations.flatMap((s) => s.subjects);
  return { total: subjects.length, approved: subjects.filter((s) => s.status === 'approved').length };
}

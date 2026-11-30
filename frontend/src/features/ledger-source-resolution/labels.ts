// F-104B: the words and limits of the duplicate resolution, its review, and the re-check and restart. No amount and no posting
// claim anywhere: a resolution is a record that a person checked something; nothing is posted or sent to QuickBooks.
import type { LedgerRecheckBody, LiveResolutions } from '@/api/types';

export type Mode = LiveResolutions['resolutions'][number]['mode'];
export type Verdict = NonNullable<LiveResolutions['resolutions'][number]['last_verdict']>;

export const IDS = { recheck: 'ledger.recheck', restart: 'ledger.restart' } as const;
/** The contract's own literals: the types fail to build if the contract renames them. */
export const RECHECK: LedgerRecheckBody['action'] = 'recheck';
export const RESTART: LedgerRecheckBody['action'] = 'restart';

export const EVIDENCE_LIMIT = 4000;
export const REASON_LIMIT = 400;
export const REASON_LONG_LIMIT = 2000;

export const MODE_WORDS: Record<Mode, string> = { reference_correction: 'Correct a reference', duplicate_alias: 'Same record, two references' };
export const MODES = Object.keys(MODE_WORDS) as Mode[];
export const PACKET_WORDS: Record<Mode, string> = { reference_correction: 'Reference correction', duplicate_alias: 'Duplicate alias' };
export const VERDICT_WORDS: Record<Verdict, string> = { confirm: 'Confirm', return: 'Return', withdraw: 'Withdraw' };

export const TEXT = {
  newLineage: 'New · no predecessor',
  continues: 'Continues an earlier capture',
  duplicate: 'Another capture of this source already exists. It isn’t clear which is right, so this capture is refused. Nothing was posted.',
  hidden: 'You can’t see the other capture.',
  thisCapture: 'This capture',
  otherCapture: 'The other capture',
  rejected: 'Correct it with the right evidence; the correction continues the same lineage.',
  verified: 'A reference only. If the source changes later, a re-check reopens it.',
  restartNote: 'This work was cancelled. A fresh instruction restarts it.',
  proposeNote: 'A second person has to review this. Nothing is posted.',
  reviewNote: 'Confirming records that this resolution was checked. Nothing is posted.',
  notRecorded: 'Not recorded',
  unavailable: 'This record is unavailable.',
  noAccess: 'You can’t see this part of the page.',
  shortly: 'Try again shortly.',
  uncertain: 'We couldn’t confirm that this was recorded. Check the page before trying again.',
  proposed: 'Resolution proposed.',
  reviewed: 'Review recorded.',
  rechecked: 'Re-check opened.',
  restarted: 'Work restarted.',
  needTwo: 'Tick at least two captures.',
  needKeep: 'Choose the capture to keep.',
  needMode: 'Choose what kind of resolution this is.',
  needReference: 'Choose the reference.',
  needChecked: 'Write what you checked.',
  needReason: 'Write a reason.',
  needNote: 'Write a note.',
} as const;

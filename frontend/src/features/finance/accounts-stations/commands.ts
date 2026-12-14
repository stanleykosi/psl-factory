// 14 Dec 2026 (FL3 Management accounts boards): the seven writes of the accounts stations, described and never sent here. Each carries the
// work's revision and the version of the station's record the page was looking at, so a page that went stale is refused by the server.
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';

import type { StationsRead } from './model';

export const IDS = {
  send: 'accounts.send_for_review',
  adjustments: 'accounts.save_adjustments',
  notes: 'accounts.save_notes',
  balance: 'accounts.save_balance',
  budget: 'accounts.save_budget',
  breakdown: 'accounts.save_breakdown',
  publish: 'accounts.publish',
} as const;

const WHO = 'Only the people who prepare the accounts can do this.';

export function stationCommands(s: StationsRead | null, workId: number): CommandDescriptor[] {
  if (s === null) return [];
  const url = `/api/v1/work/${workId}/accounts-stations`;
  const one = (id: string, label: string, who: keyof StationsRead['can'], version: number | undefined, reason?: string | null) =>
    makeCommand({ id, label, url, tokens: { expected_revision: s.work_revision }, fixed: { expected_version: version ?? 0 }, successStatuses: [201], disabledReason: reason ?? (s.can[who] ? undefined : WHO) });
  return [
    one(IDS.send, 'Send for review', 'lineup', s.records.lineup?.version),
    one(IDS.adjustments, 'Save the adjustments', 'adjustments', s.records.adjustments?.version, s.worked ? null : 'Send the accounts for review first.'),
    one(IDS.notes, 'Save the notes for review', 'notes', s.records.notes?.version, s.worked ? null : 'Send the accounts for review first.'),
    one(IDS.balance, 'Save the draft and flag it', 'balance', s.records.balance?.version, s.worked ? null : 'Send the accounts for review first.'),
    one(IDS.budget, 'Import the budget', 'budget', s.records.budget?.version, s.worked ? null : 'Send the accounts for review first.'),
    one(IDS.breakdown, 'Save the breakdown', 'breakdown', s.records.breakdown?.version, s.worked ? null : 'Send the accounts for review first.'),
    one(IDS.publish, 'Publish the accounts', 'publish', s.records.publish?.version, s.publish_ready ? null : s.publish_why_not ?? 'Not ready to publish.'),
  ];
}

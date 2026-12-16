// 14 Dec 2026 (FL4, FL5, FL8 boards): the one new write the three Finance lines share, "I checked this station" (POST /work/{id}/station-record).
// The server decides who may record, in what order and with what; this only describes the press from the read's own tokens.
import { makeCommand, type CommandDescriptor } from '@/features/workspace/adapter';

export const NO_VERSION = 'We don’t have this item’s current version yet. Reload and try again.';

type Tokens = { expected_revision: number | null; case_revision: number | null };

export function recordCommand(id: string, label: string, station: string, workId: number, read: Tokens): CommandDescriptor {
  const known = read.expected_revision === null || read.case_revision === null ? NO_VERSION : undefined;
  return makeCommand({
    id,
    label,
    url: `/api/v1/work/${workId}/station-record`,
    tokens: { expected_revision: read.expected_revision, case_revision: read.case_revision },
    action: null,
    fixed: { station },
    disabledReason: known,
    successStatuses: [200],
  });
}

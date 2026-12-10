'use client';

// 10 Dec 2026 (L06 board, station 1): the PM sets the issue's owner by choosing a person of the project. Nothing is uploaded: the issue's
// own record is the source, and the server keeps who set the owner and when. The people are the register's own list (those the server
// lets own an issue). The same picker is on the owner station while there is no owner, since that is where the page opens.
import { useState, type ReactNode } from 'react';

import { Select } from '@/components';
import { FieldRow } from '@/features/stations/rows';
import type { PrimaryAction } from '@/features/work-item/live/StationLayout';

import { emptyOwner, NO_OWNERS, ownerHeld, ownerInputs } from './issueFollowupCommands';
import type { Props } from './IssueStations';

/** The picker field and the receipt's button, or nothing when the read offers no way to set an owner or the issue has one. */
export function useOwnerPicker({ readback, panel, show, assign, owners, proofs }: Props): { field: ReactNode; action: PrimaryAction | undefined } {
  const [owner, setOwner] = useState('');
  const none = readback.followup.team.assignment_id === null;
  if (!show.assign || !assign || !none) return { field: null, action: undefined };
  const chosen = owners.some((o) => String(o.id) === owner) ? owner : '';
  const form = { ...emptyOwner(), owner: chosen };
  const held = proofs.loading ? 'Loading the people.' : proofs.failed ? 'We couldn’t load the people. Reload the page to try again.' : ownerHeld(form, owners.length, proofs.proofs.length);
  const reason = assign.disabledReason ?? panel.lockedReason(assign.id) ?? held;
  const press = async () => {
    if (held !== null) return;
    if ((await panel.run('assign', assign, ownerInputs(form))) === 'sent') setOwner('');
  };
  const field = (
    <FieldRow label="Who owns it" why="The owner acknowledges the issue and reports. Choose from the people on this project. Nothing needs to be uploaded.">
      {owners.length === 0 && !proofs.loading && !proofs.failed ? (
        <p className="wr-line">{NO_OWNERS} PSL to confirm who may own issues on this project.</p>
      ) : (
        <Select
          label="Owner"
          hideLabel
          placeholder={proofs.loading ? 'Loading' : 'Choose a person'}
          options={owners.map((o) => ({ value: String(o.id), label: o.name }))}
          value={chosen || undefined}
          onChange={setOwner}
          disabled={panel.busy || proofs.loading || proofs.failed}
        />
      )}
    </FieldRow>
  );
  const action: PrimaryAction = { label: 'Set the owner', onClick: () => void press(), reason, busy: panel.pending === assign.id, busyLabel: 'Working…', disabled: panel.busy };
  return { field, action };
}

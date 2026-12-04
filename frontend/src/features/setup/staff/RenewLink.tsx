'use client';

// 4 Dec 2026: a fresh join link for someone invited but not yet set up. Links are never stored, so an earlier link cannot
// be shown again; this issues a new invitation for the same person, role and team (the earlier link stops working), and
// shows the new link to copy. The server checks the same invitation authority as the first invite.
import { useEffect, useRef, useState } from 'react';

import { Callout, Drawer } from '@/components';

import { failureNotice, useSetupWrite } from '../writes';
import { JoinLink } from '../people/InviteDrawer';
import { readInviteOptions, sendInvitation, type Invited } from '../people/api';
import type { Invitation } from './api';

/** `leadTeamId` is set when a team lead renews a member's link: the server then checks the lead's own authority for that team. */
export function RenewLink({ row, leadTeamId, onClose, onRenewed }: { row: Invitation; leadTeamId?: number; onClose: () => void; onRenewed: () => void }) {
  const [invited, setInvited] = useState<Invited | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { run } = useSetupWrite();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void (async () => {
      if (!row.role || !row.mode) {
        setProblem('This invitation has no role on record, so a new link has to be sent from “Invite someone”.');
        return;
      }
      let options;
      try {
        options = await readInviteOptions(row.case_id, leadTeamId);
      } catch {
        setProblem('We couldn’t prepare a new link. Try again.');
        return;
      }
      const result = await run(() => sendInvitation(row.case_id, {
        revision: options.revision, name: row.name, username: row.username, email: row.email,
        authority_id: options.authority_id, membership_id: options.membership_id, role: row.role as never, mode: row.mode as never,
        team_id: row.team_id ?? null, preceding_id: row.id,
      }));
      if (!result) return;
      if (result.ok) {
        // The list is read again when the drawer closes, so the new link stays on screen to copy.
        setInvited(result.value);
      } else {
        setProblem(failureNotice(result.error).text);
      }
    })();
  }, [row, leadTeamId, run]);

  const close = () => {
    if (invited) onRenewed();
    onClose();
  };

  return (
    <Drawer title={`New join link for ${row.name}`} eyebrow="STAFF" subline={row.access} onClose={close}>
      {problem && <Callout kind="problem">{problem}</Callout>}
      {!problem && !invited && <p className="setup-help" role="status">Preparing a new link…</p>}
      {invited && <JoinLink invited={invited} onClose={close} />}
    </Drawer>
  );
}

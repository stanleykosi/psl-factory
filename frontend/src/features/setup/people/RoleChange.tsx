'use client';

// Change one person's primary role: choose the role, read what would be added and removed, say why, then confirm. The server checks the
// reviewed access again when it is confirmed; a lost answer is retried under the same operation key, so it can never apply twice.
import { useRef, useState } from 'react';

import { Button, Callout, Drawer, Select, TextArea, useToast } from '@/components';

import { OutcomeNotice, type Notice } from '../Notice';
import { asApiError, useRead } from '../read';
import { failureNotice, useSetupWrite } from '../writes';
import { applyRole, readRoleReview, type RoleReview, type TeamMember } from './api';

const NONE = '__none__';

export function RoleChange({ caseId, person, onClose, onChanged }: { caseId: string; person: TeamMember; onClose: () => void; onChanged: () => void }) {
  const review = useRead(() => readRoleReview(caseId, person.person_id));
  const [picked, setPicked] = useState<string>();
  const [preview, setPreview] = useState<RoleReview['preview']>(null);
  const [reading, setReading] = useState(false);
  const generation = useRef(0);
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState<string>();
  const [notice, setNotice] = useState<Notice | null>(null);
  const toast = useToast();
  const [operation] = useState(() => crypto.randomUUID());
  const { busy, run } = useSetupWrite();

  const choose = async (value: string) => {
    const ticket = ++generation.current;
    setPicked(value);
    setPreview(null);
    setNotice(null);
    setReading(true);
    try {
      const body = await readRoleReview(caseId, person.person_id, value === NONE ? '' : value);
      if (ticket !== generation.current) return;
      if (!body.preview || (body.preview.selected === null ? NONE : body.preview.selected.key) !== value) {
        setNotice({ tone: 'problem', text: 'We couldn’t verify the selected role. Choose the role again.' });
        return;
      }
      setPreview(body.preview);
    } catch (error) {
      if (ticket === generation.current) setNotice(failureNotice(asApiError(error)));
    } finally {
      if (ticket === generation.current) setReading(false);
    }
  };

  const canConfirm = !reading && preview?.changed && (preview.selected?.key ?? NONE) === picked;
  const confirm = async () => {
    if (!canConfirm || !preview || busy) return;
    if (!reason.trim()) return setReasonError('Say why this role is changing.');
    setReasonError(undefined);
    const result = await run(() => applyRole(caseId, person.person_id, { role_key: preview.selected?.key ?? null, fingerprint: preview.fingerprint, reason: reason.trim(), operation }));
    if (!result) return;
    if (result.ok) {
      // D-151: what a press did is a toast, not a success callout.
      const name = picked === NONE ? 'none' : data?.roles.find((r) => r.key === picked)?.name;
      toast.show(`${person.name}’s primary role is now ${name}.`);
      onChanged();
      onClose();
    } else {
      setNotice(failureNotice(result.error));
    }
  };

  const data = review.state.status === 'ready' ? review.state.data : null;
  const current = data?.current ? data.current.name : 'none set';
  return (
    <Drawer title={`Change role for ${person.name}`} eyebrow="PRIMARY ROLE" subline={data ? `Now: ${current}` : undefined} onClose={onClose}>
      <div className="people-form">
        {review.state.status === 'loading' && <p className="setup-help" role="status">Loading…</p>}
        {review.state.status === 'error' && (
          <Callout kind="problem" announce={false}>{review.state.error.kind === 'forbidden' ? 'You can’t change this person’s role.' : review.state.error.message}</Callout>
        )}
        {data && (
          <>
            <Select label="New primary role" placeholder="Choose a role" value={picked} disabled={busy}
              options={[...data.roles.map((r) => ({ value: r.key, label: r.name, hint: r.description || undefined })), { value: NONE, label: 'No primary role' }]} onChange={(v) => void choose(v)} />
            {reading && <p className="setup-help" role="status">Checking what changes…</p>}
            {preview && !preview.changed && <Callout kind="info" announce={false}>This is already their role. Nothing would change.</Callout>}
            {preview?.changed && (
              <>
                <Changes title="Access they would gain" items={preview.added} />
                <Changes title="Access they would lose" items={preview.removed} />
                <TextArea label="Why is this changing?" value={reason} limit={1000} error={reasonError} onChange={(e) => { setReason(e.target.value); setReasonError(undefined); }} />
              </>
            )}
            {notice && <OutcomeNotice notice={notice} />}
            <div className="people-actions">
              <Button busy={busy} disabled={!canConfirm} onClick={() => void confirm()}>Confirm change</Button>
              <Button kind="secondary" onClick={onClose}>Cancel</Button>
            </div>
          </>
        )}
      </div>
    </Drawer>
  );
}

function Changes({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <p className="setup-plain"><strong>{title}</strong></p>
      {items.length === 0 ? <p className="setup-help">None.</p> : <ul className="people-changes">{items.map((i) => <li key={i}>{i}</li>)}</ul>}
    </div>
  );
}

'use client';

// F-103B: the verdict on the forecast (or on the group's version): the role from the read's review_roles only, one evidence item the work already
// holds (not for a group version, whose body has no evidence field), and a note that is always needed. Nothing is preselected. The form keeps what was
// typed when a press is refused and clears only when the write was accepted; "approved" is said by the sections after the re-read, never here.
import { useId, useState } from 'react';

import type { LiveForecast } from '@/api/types';
import { Select, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { NOTE_LIMIT, TEXT, reviewHeld, reviewInputs } from './forecastCommands';
import { Press, pressReason, type Send } from './Press';
import type { ForecastEvidence } from './useForecastEvidence';

export function EvidenceSelect({ evidence, value, onChange, label = 'Evidence' }: { evidence: ForecastEvidence; value: string; onChange: (v: string) => void; label?: string }) {
  if (evidence.status === 'loading') return <p className="wr-line">{TEXT.evidenceLoading}</p>;
  if (evidence.status === 'failed') return <p className="wr-line">{TEXT.evidenceFailed}</p>;
  if (evidence.choices.length === 0) return <p className="wr-line">{TEXT.noEvidence}</p>;
  return <Select label={label} placeholder="Choose the evidence" options={evidence.choices.map((c) => ({ value: String(c.id), label: c.label }))} value={value} onChange={onChange} />;
}

// The verdict needs no evidence of its own: any evidence on file may be attached, and with none the forecast's own record stands.
function ReviewEvidence({ evidence, value, onChange }: { evidence: ForecastEvidence; value: string; onChange: (v: string) => void }) {
  if (evidence.status === 'ready' && evidence.choices.length > 0) {
    return (
      <>
        <Select label="More evidence (optional)" placeholder="Choose the evidence" options={evidence.choices.map((c) => ({ value: String(c.id), label: c.label }))} value={value} onChange={onChange} />
        <p className="wr-line">{TEXT.ownRecord}</p>
      </>
    );
  }
  return <p className="wr-line">{TEXT.ownRecord}</p>;
}

const VERDICTS = [
  ['approve', 'primary'],
  ['return', 'secondary'],
  ['reject', 'reject'],
] as const;

export function ReviewForm({ send, command, roles, decisions, group, evidence }: { send: Send; command: CommandDescriptor; roles: string[]; decisions: LiveForecast['decisions']; group: boolean; evidence: ForecastEvidence }) {
  const [role, setRole] = useState(roles.length === 1 ? roles[0] : '');
  const [chosen, setChosen] = useState('');
  const [note, setNote] = useState('');
  const held = reviewHeld({ role, evidence: chosen, note });
  const why = pressReason(send, command, held);
  const whyId = useId();
  // the heading names the role as the read sends it (several roles: the plain word)
  const heading = group ? 'Group version review' : roles.length === 1 ? `${roles[0]} review` : 'Review';
  const labels = { approve: group ? 'Approve group version' : 'Approve forecast', return: 'Return with a note', reject: 'Reject' };

  const press = async (verdict: string) => {
    if (held !== null) return;
    if ((await send.run(command, reviewInputs({ role, verdict, evidence: chosen, note }, group))) === 'sent') {
      setChosen('');
      setNote('');
    }
  };

  return (
    <section className="wr-block" aria-label={heading}>
      <h3 className="wr-head">{heading}</h3>
      {roles.length === 1 ? (
        <p className="wr-line">Reviewing as {roles[0]}</p>
      ) : (
        <Select label="Role" placeholder="Choose your role" options={roles.map((r) => ({ value: r, label: r }))} value={role} onChange={setRole} />
      )}
      {!group && <ReviewEvidence evidence={evidence} value={chosen} onChange={setChosen} />}
      <TextArea label="Note (needed)" limit={NOTE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
      {why !== null && (
        <p id={whyId} className="wr-line">
          {why}
        </p>
      )}
      <div className="wr-buttons">
        {VERDICTS.filter(([verdict]) => Array.isArray(decisions?.[verdict]) &&
          decisions[verdict].some(r => roles.includes(r) && (!role || r === role))).map(([verdict, kind]) => (
          <Press key={verdict} send={send} command={command} label={labels[verdict]} kind={kind} held={held} sharedReason={whyId} onPress={() => void press(verdict)} />
        ))}
      </div>
    </section>
  );
}

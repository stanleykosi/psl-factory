'use client';

// F-111B: the fields the issue page's forms share. A proof is chosen from the list the server serves (kind and version shown, the id
// kept inside); nothing is preselected, there is no upload, and an empty list says so and holds the form.
import { Select, TextField } from '@/components';

import { CHANNELS, LIMITS, NO_PROOF, type ReplyFields } from './issueFollowupCommands';

export type ProofList = { id: number; version: number; kind: string }[];
const words = (kind: string) => {
  const spaced = kind.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};

/** `optional`: a person's own update is its own record, so a proof may be added but is never asked for. */
export function ProofSelect({ proofs, value, onChange, disabled, loading = false, failed = false, optional = false, fix = false }: { proofs: ProofList; value: string; onChange: (v: string) => void; disabled: boolean; loading?: boolean; failed?: boolean; optional?: boolean; fix?: boolean }) {
  // a choice that has left the list is not a choice
  const chosen = proofs.some((p) => String(p.id) === value) ? value : undefined;
  if (!loading && !failed && proofs.length === 0) return optional ? null : <p className="wr-line">{fix ? 'No proof of a fix is available to attach.' : NO_PROOF}</p>;
  return (
    <Select
      label={optional ? 'Proof · optional' : fix ? 'Proof of the fix' : 'Proof'}
      placeholder={loading ? 'Loading' : failed ? 'We couldn’t load the proofs' : optional ? 'No proof' : fix ? 'Choose the proof of the fix' : 'Choose a proof'}
      options={proofs.map((p) => ({ value: String(p.id), label: `${words(p.kind)} · version ${p.version}` }))}
      value={chosen}
      onChange={onChange}
      disabled={disabled || loading || failed}
    />
  );
}

export function TeamFields({ form, set, disabled }: { form: ReplyFields; set: <K extends keyof ReplyFields>(key: K, value: string) => void; disabled: boolean }) {
  return (
    <>
      <TextField label="Who replied" maxLength={LIMITS.party} value={form.party} disabled={disabled} onChange={(ev) => set('party', ev.target.value)} />
      <Select label="How they replied" placeholder="Choose how" options={CHANNELS.map((c) => ({ value: c.value, label: c.label }))} value={form.channel || undefined} onChange={(v) => set('channel', v)} disabled={disabled} />
      <TextField label="When they replied" optional type="datetime-local" value={form.respondedAt} disabled={disabled} onChange={(ev) => set('respondedAt', ev.target.value)} />
      <TextField label="Source reference" maxLength={LIMITS.source} value={form.sourceRef} disabled={disabled} onChange={(ev) => set('sourceRef', ev.target.value)} />
    </>
  );
}

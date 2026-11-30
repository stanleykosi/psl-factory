'use client';

// F-110B: the request, the two inputs and the optional HR snapshot a successor or a correction names. The lists are read when the
// form is opened (never on load). Nothing is preselected except what the caller passes; "No snapshot" is a choice that sends null.
// What the person has picked is reported upward as an InputSet; the parent decides whether it may be sent.
import { useEffect, useState } from 'react';

import { Select } from '@/components';

import { readRequests, readStartChoices, type RequestChoice, type StartChoices } from './payrollRunApi';
import type { InputSet } from './payrollRunWrites';

export const NO_CHOICES = 'No replacement inputs are available to you.';
const NONE = 'none';

type Props = { caseId: string; initialRequest?: number; initialSnapshot?: number | null; onChange: (set: InputSet) => void };

export function ReplacePicker({ caseId, initialRequest, initialSnapshot, onChange }: Props) {
  const [requests, setRequests] = useState<RequestChoice[] | null>(null);
  const [request, setRequest] = useState<string | undefined>(initialRequest === undefined ? undefined : String(initialRequest));
  const [choices, setChoices] = useState<StartChoices | null>(null);
  const [snapshot, setSnapshot] = useState<string | undefined>(undefined);

  useEffect(() => {
    let live = true;
    void readRequests(caseId).then((list) => live && setRequests(list));
    return () => void (live = false);
  }, [caseId]);
  useEffect(() => {
    if (request === undefined) return;
    let live = true;
    void readStartChoices(caseId, Number(request)).then((c) => {
      if (!live) return;
      setChoices(c);
      // a correction starts from the run's own snapshot when this request offers it; otherwise nothing is chosen
      setSnapshot(c.snapshots.length === 0 ? NONE : initialSnapshot === undefined ? undefined : initialSnapshot === null ? NONE : c.snapshots.some((s) => s.id === initialSnapshot) ? String(initialSnapshot) : undefined);
    });
    return () => void (live = false);
  }, [caseId, request, initialSnapshot]);

  const ready = request !== undefined && choices !== null;
  const snapshotId = snapshot === undefined || snapshot === NONE ? null : Number(snapshot);
  const chosen = ready && (choices.snapshots.length === 0 || snapshot !== undefined);
  const inputIds = ready && chosen ? choices.inputs.map((i) => i.id) : [];
  const key = `${request}|${inputIds.join(',')}|${snapshotId}`;
  useEffect(() => {
    onChange({ requestId: request === undefined ? null : Number(request), inputIds, hrSnapshotId: snapshotId });
    // the key stands for the three values; onChange is the parent's setter
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (requests === null) return <p className="wr-line">Loading…</p>;
  if (requests.length === 0) return <p className="wr-line">{NO_CHOICES}</p>;
  return (
    <>
      <Select label="Request" placeholder="Choose a request" options={requests.map((r) => ({ value: String(r.id), label: `${r.reference} · ${r.period}` }))} value={request} onChange={(v) => { setChoices(null); setRequest(v); }} />
      {request !== undefined && choices === null && <p className="wr-line">Loading…</p>}
      {choices !== null && choices.inputs.length !== 2 && <p className="wr-line">{NO_CHOICES}</p>}
      {choices !== null && choices.inputs.length === 2 && (
        <>
          <p className="wr-line">Inputs: {choices.inputs.map((i) => `${i.provider} · version ${i.version}`).join(' and ')}</p>
          {choices.snapshots.length > 0 && (
            <Select label="HR staff snapshot" placeholder="Choose a snapshot" options={[{ value: NONE, label: 'No snapshot' }, ...choices.snapshots.map((s) => ({ value: String(s.id), label: `Snapshot ${s.id} · ${s.period}` }))]} value={snapshot} onChange={setSnapshot} />
          )}
        </>
      )}
    </>
  );
}

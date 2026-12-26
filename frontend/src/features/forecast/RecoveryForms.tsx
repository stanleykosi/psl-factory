'use client';

// Held jobs use the available operator actions directly. For uncertain delivery, record the outcome first, then
// retry or cancel what the read says can be retried or operated. The recorded state is shown first; nothing is ever resent from this page by recording.
// Retry and cancel each open a confirm step that names the action and the job and needs the typed reason; only the confirm sends. No attempt count or
// remaining retries is shown because the read carries none.
import { useState } from 'react';

import type { LiveForecast } from '@/api/types';
import { Button, FileUpload, RadioGroup, TextArea } from '@/components';
import type { CommandDescriptor } from '@/features/workspace/adapter';

import { IDS, REASON_LIMIT, TEXT, observableJobs, observeHeld, observeInputs, operateHeld, operateInputs, reasonHeld } from './forecastCommands';
import { outcomeWords, words } from './labels';
import { Press, pressReason, type Send } from './Press';

type Job = LiveForecast['jobs'][number];

const OUTCOMES = [
  { value: 'delivered', label: 'It was delivered' },
  { value: 'not_delivered', label: 'It was not delivered' },
  { value: 'unknown', label: 'I can’t tell yet' },
];

function ObserveForm({ send, command, job }: { send: Send; command: CommandDescriptor; job: Job }) {
  const [outcome, setOutcome] = useState('');
  const [proof, setProof] = useState<File | null>(null);
  const held = observeHeld({ outcome, proof });
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, observeInputs({ jobId: job.id, outcome, proof }))) === 'sent') {
      setOutcome('');
      setProof(null);
    }
  };
  return (
    <div className="wr-block" role="group" aria-label={`Record what happened to job ${job.id}`}>
      <RadioGroup legend="Record what happened" options={OUTCOMES} value={outcome || undefined} onChange={setOutcome} disabled={send.busy} />
      <FileUpload
        label={outcome === 'unknown' ? 'Proof (optional)' : 'Proof'}
        state={proof ? { status: 'uploaded', name: proof.name, size: proof.size } : { status: 'empty' }}
        disabledReason={send.busy ? 'A change is being sent.' : undefined}
        onFile={setProof}
        onRetry={() => undefined}
        onRemove={() => setProof(null)}
      />
      <p className="wr-line">Recording this does not send anything again.</p>
      <div className="wr-buttons">
        <Press send={send} command={command} label="Record" kind="secondary" held={held} onPress={() => void press()} />
      </div>
    </div>
  );
}

function Confirm({ send, command, job, operation, onClose }: { send: Send; command: CommandDescriptor; job: Job; operation: 'retry' | 'cancel'; onClose: () => void }) {
  const [reason, setReason] = useState('');
  const held = reasonHeld(reason);
  const name = operation === 'retry' ? 'Retry' : 'Cancel delivery';
  const press = async () => {
    if (held !== null) return;
    if ((await send.run(command, operateInputs({ jobId: job.id, operation, reason }))) === 'sent') onClose();
  };
  return (
    <div className="wr-block" role="group" aria-label={`${name} job ${job.id}`}>
      <h4 className="wr-sub">
        {name}: job {job.id}
      </h4>
      <p className="wr-line">{TEXT.notResent}</p>
      <TextArea label="Reason (needed)" limit={REASON_LIMIT} value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <div className="wr-buttons">
        <Press send={send} command={command} label={`Confirm: ${name.toLowerCase()}`} kind={operation === 'cancel' ? 'reject' : 'primary'} held={held} onPress={() => void press()} />
        <Button kind="secondary" disabled={send.busy} onClick={onClose}>
          Back
        </Button>
      </div>
    </div>
  );
}

function JobBlock({ forecast, job, send, observe, operate }: { forecast: LiveForecast; job: Job; send: Send; observe: CommandDescriptor | undefined; operate: CommandDescriptor | undefined }) {
  const [confirming, setConfirming] = useState<'retry' | 'cancel' | null>(null);
  const o = job.status === 'held' ? null : forecast.observation;
  const button = (operation: 'retry' | 'cancel', label: string) => {
    const reason = operate ? pressReason(send, operate, operateHeld(forecast, job, operation)) : TEXT.loading;
    return (
      <Button kind="secondary" disabled={send.busy || reason !== null} reason={reason} onClick={() => setConfirming(operation)}>
        {label}
      </Button>
    );
  };
  return (
    <section className="wr-block" aria-label={`Delivery job ${job.id}`}>
      <h4 className="wr-sub">Delivery job {job.id}</h4>
      <p className="wr-line">
        {`Status: ${words(job.status)}`}
        {o ? ` · ${outcomeWords(o.outcome)}${o.has_proof ? ' · Proof on file' : ''}` : ' · Nothing recorded yet'}
      </p>
      <p className="wr-line">{TEXT.notResent}</p>
      {observe && <ObserveForm send={send} command={observe} job={job} />}
      {operate && (
        <div className="wr-buttons">
          {button('retry', 'Retry')}
          {button('cancel', 'Cancel delivery')}
        </div>
      )}
      {operate && confirming && operateHeld(forecast, job, confirming) === null && <Confirm send={send} command={operate} job={job} operation={confirming} onClose={() => setConfirming(null)} />}
    </section>
  );
}

export function RecoveryForms({ forecast, send, commands }: { forecast: LiveForecast; send: Send; commands: CommandDescriptor[] }) {
  const observable = observableJobs(forecast);
  const jobs = forecast.jobs.filter((job) => job.status === 'held' || job.can_retry || job.can_operate || observable.includes(job));
  const observe = commands.find((c) => c.id === IDS.observe);
  const operate = commands.find((c) => c.id === IDS.operate);
  if (jobs.length === 0) return null;
  return (
    <section className="wr-block" aria-label="Record what happened">
      <h3 className="wr-head">What happened to the delivery</h3>
      {jobs.map((job) => (
        <JobBlock key={job.id} forecast={forecast} job={job} send={send} observe={observable.includes(job) ? observe : undefined} operate={operate} />
      ))}
    </section>
  );
}

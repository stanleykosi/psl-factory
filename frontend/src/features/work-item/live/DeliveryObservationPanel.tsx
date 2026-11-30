'use client';

// F-93: "Confirm what happened" on a live work item: the person records what happened to an uncertain send (arrived, did not
// arrive, can't tell), with a reason and a proof. Drawn only on what the tracking read serves (the flag, this item's own URL and an
// uncertain effect); the server decides who may record. Two calls from one press: the proof (once; kept if the next call fails),
// then the observation through useWorkCommand. Recording never resends, reminds, verifies or approves anything, and the page says
// none of those. An unknown answer is settled by reading the list; nothing is sent again on its own.
import { useId, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';
import type { LiveTracking, LiveWorkItem } from '@/api/types';
import { Button, RadioGroup, TextArea, useToastWhen } from '@/components';
import { attachProof, findObservation, findProof, proofsUrl, readObservations, readProofs, sameOriginUrl, type Effect, type Outcome } from '@/features/workspace/deliveryObservation';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import { observeCommands } from '@/features/workspace/workItemCommands';
import { useScopedWriteLock } from '@/features/workspace/useWriteLock';
import { useWorkCommand, WORK_COMMAND_TEXT } from '@/features/workspace/useWorkCommand';

import { words } from './model';

import './DeliveryObservationPanel.css';

const REASON_LIMIT = 4000;
export const OBSERVE_TEXT = {
  intro: 'We could not confirm that this was delivered. Nothing is resent until a person confirms what happened.',
  uncertain: 'We couldn’t confirm that this was recorded. Check the page before trying again.',
  proofUncertain: 'We couldn’t confirm that the proof was attached. Check the page before trying again.',
  proofMissing: 'The proof was not attached. Nothing was recorded. Try again.',
  unreadable: 'Recorded. We couldn’t reload the item; reload the page to see its state.',
  footer: 'Your choice is recorded with your name.',
} as const;
const OUTCOMES: { value: Outcome; label: string; detail: string; recorded: string }[] = [
  { value: 'delivered', label: 'It arrived.', detail: 'The invoice reached the client.', recorded: 'It arrived' },
  { value: 'not_delivered', label: 'It didn’t arrive.', detail: 'It did not reach the client.', recorded: 'It didn’t arrive' },
  { value: 'unknown', label: 'I can’t tell yet.', detail: 'We could not find out.', recorded: 'We can’t tell yet' },
];

type Problem = { text: string; detail?: string };
type Recorded = { outcome: Outcome; recordedAt: string | null };
type Reload = () => Promise<LiveWorkItem | null>;

const recordedWhen = (at: string | null) => (at ? new Date(at).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : null);

export function DeliveryObservationPanel({ item, tracking, reload, onAccessLost }: { item: LiveWorkItem; tracking: LiveTracking | null; reload: Reload; onAccessLost: (error: ApiError) => void }) {
  // Nothing is drawn while the tracking read is missing, and nothing when it does not serve a way to record.
  const entries = observeCommands(item, tracking);
  if (!tracking || entries.length === 0) return null;
  const intro = tracking.facts.sent !== true && tracking.facts.receipt !== true;
  return (
    <>
      {entries.map(({ effect, command }) => (
        <EffectPanel key={effect.job_id} item={item} effect={effect} command={command} intro={intro} several={entries.length > 1} reload={reload} onAccessLost={onAccessLost} />
      ))}
    </>
  );
}

function EffectPanel({ item, effect, command, intro, several, reload, onAccessLost }: { item: LiveWorkItem; effect: Effect; command: ReturnType<typeof observeCommands>[number]['command']; intro: boolean; several: boolean; reload: Reload; onAccessLost: (error: ApiError) => void }) {
  const ids = useId();
  const send = useWorkCommand({ item, reload, onAccessLost });
  const shared = useScopedWriteLock(String(item.id));
  const pressing = useRef(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [reason, setReason] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  // the proof already attached for the chosen file: a retry after a failed observation sends only the observation
  const [attached, setAttached] = useState<{ upload_id: number; evidence_id: number } | null>(null);
  const [stage, setStage] = useState<'uploading' | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [proofLock, setProofLock] = useState<number | null>(null);
  const [recorded, setRecorded] = useState<Recorded | null>(null);
  const words_ = OUTCOMES.find((o) => o.value === recorded?.outcome);
  const recordedText = recorded && words_ ? `Recorded: ${words_.recorded}${recorded.recordedAt ? `, ${recordedWhen(recorded.recordedAt)}` : ''}.` : null;
  useToastWhen(recordedText);

  const proofsRoute = sameOriginUrl(item.proofs_url, proofsUrl(item.id));
  const heldProof = proofLock !== null && proofLock === item.revision;
  const lockedBeside = send.lockedReason(command.id);
  const working = send.pending !== null || shared.pending !== null || stage !== null;
  const reasonText = reason.trim();
  const why =
    outcome === null ? 'Choose what happened.' : reasonText === '' ? 'Write a reason.' : file === null ? 'Attach proof first.' : (command.disabledReason ?? (heldProof || lockedBeside ? WORK_COMMAND_TEXT.lockedBeside : null));
  const done = recorded !== null;

  const fail = async (error: unknown): Promise<void> => {
    const e = error instanceof ApiError ? error : networkError();
    switch (e.kind) {
      case 'unauthenticated':
      case 'not_found':
        return onAccessLost(e);
      case 'forbidden':
        setProblem({ text: 'You can’t do this.', detail: e.message });
        await reload();
        return;
      case 'csrf':
        return setProblem({ text: WORK_COMMAND_TEXT.csrf });
      case 'stale':
        await reload();
        return setProblem({ text: WORK_COMMAND_TEXT.changed, detail: e.message });
      case 'invalid':
        return setProblem({ text: e.message, ...(e.fields[0] ? { detail: e.fields[0].message } : {}) });
      case 'rate_limited':
      case 'read_limited':
        return setProblem({ text: WORK_COMMAND_TEXT.shortly });
      case 'bad_request':
      case 'too_large':
      case 'unsupported':
        return setProblem({ text: e.message });
      default:
        return setProblem({ text: e.status === 503 ? WORK_COMMAND_TEXT.shortly : e.message });
    }
  };

  // The proof call; resolves to the evidence id, or null when nothing may go on (the problem is set).
  const proofStep = async (upload: UploadedFile): Promise<number | null> => {
    if (attached && attached.upload_id === upload.upload_id) return attached.evidence_id;
    if (!proofsRoute || item.case_revision === null) return null;
    setStage('uploading');
    try {
      const evidence = await attachProof(proofsRoute, upload.upload_id, item.case_revision);
      setAttached({ upload_id: upload.upload_id, evidence_id: evidence });
      return evidence;
    } catch (caught) {
      const e = caught instanceof ApiError ? caught : networkError();
      if (e.kind !== 'network' && !(e.kind === 'server' && e.status !== 503)) {
        await fail(e);
        return null;
      }
      // It may or may not have been attached: read the list before any second proof is sent.
      try {
        const held = findProof(await readProofs(proofsRoute), upload);
        if (held) {
          setAttached({ upload_id: upload.upload_id, evidence_id: held.evidence_id });
          return held.evidence_id;
        }
        setProblem({ text: OBSERVE_TEXT.proofMissing });
      } catch {
        setProofLock(item.revision);
        setProblem({ text: OBSERVE_TEXT.proofUncertain });
      }
      return null;
    } finally {
      setStage(null);
    }
  };

  const settle = async (sent: { outcome: Outcome; proof_id: number; reason: string }, found: boolean) => {
    const url = command.url;
    let at: string | null = null;
    try {
      const listed = findObservation(await readObservations(url), { effect, ...sent });
      if (listed) {
        at = listed.recorded_at;
        found = true;
      }
    } catch {
      // the list could not be read: an accepted write is still recorded; an unknown one stays locked
    }
    if (found) {
      send.clearNotice();
      setProblem(null);
      setRecorded({ outcome: sent.outcome, recordedAt: at });
    }
  };

  const press = async () => {
    if (pressing.current || why !== null || done || outcome === null || file === null || !shared.begin('work.proof')) return;
    pressing.current = true;
    setProblem(null);
    send.clearNotice();
    let proofId: number | null;
    try {
      proofId = await proofStep(file);
    } finally {
      shared.end();
    }
    try {
      if (proofId === null) return;
      const sent = { outcome, proof_id: proofId, reason: reasonText };
      const result = await send.run(command, sent);
      if (result === 'sent' || result === 'unknown') await settle(sent, result === 'sent');
    } finally {
      pressing.current = false;
    }
  };

  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const shown: Problem | null = problem ?? (notice ? (notice.text === WORK_COMMAND_TEXT.uncertain ? { text: OBSERVE_TEXT.uncertain } : notice.text === WORK_COMMAND_TEXT.unreadable ? { text: OBSERVE_TEXT.unreadable } : notice) : null);
  const heading = `${ids}-head`;

  return (
    <section className="obs-panel" aria-labelledby={heading} aria-busy={working}>
      <h2 id={heading} className="obs-panel__head">
        Confirm what happened
      </h2>
      <div className="obs-panel__body">
        {several && <p className="obs-panel__kind">{words(effect.job_type)}</p>}
        {intro && <p>{OBSERVE_TEXT.intro}</p>}
        {shown && (
          <div className="psl-callout psl-callout--problem" role="alert">
            <span>
              {shown.text}
              {shown.detail ? ` ${shown.detail}` : ''}
            </span>
          </div>
        )}
        {done ? (
          <p role="status">
            {recordedText} {item.status_label ? `This item is now: ${item.status_label}.` : ''}
          </p>
        ) : (
          <>
            <RadioGroup
              legend="What happened"
              hideLegend
              cards
              name={`${ids}-outcome`}
              value={outcome ?? undefined}
              disabled={working}
              onChange={(value) => setOutcome(value as Outcome)}
              options={OUTCOMES.map((o) => ({ value: o.value, label: o.label, detail: o.detail }))}
            />
            <TextArea label="Reason" value={reason} limit={REASON_LIMIT} maxLength={REASON_LIMIT} disabled={working} onChange={(e) => setReason(e.target.value)} />
            <EvidencePicker
              caseId={item.case_id}
              value={file}
              onChange={(next) => {
                setFile(next);
                setAttached(null);
              }}
              label="Proof"
              accept={['.pdf']}
              disabledReason={working ? 'Working…' : proofsRoute ? undefined : 'We can’t attach proof to this item.'}
            />
            <div className="obs-panel__button">
              <Button
                disabled={working || why !== null}
                busy={working}
                busyLabel={stage === 'uploading' ? 'Uploading proof…' : 'Working…'}
                reason={why}
                onClick={() => void press()}
              >
                {command.label}
              </Button>
            </div>
            <p className="obs-panel__foot">{OBSERVE_TEXT.footer}</p>
          </>
        )}
      </div>
    </section>
  );
}

'use client';

// F-104: the ledger source panel's own part (the adapter's `Actions` slot): the proof link, the observe form and the review form.
// Which form is drawn is the read's answer (`can_observe`, `review_options`); the page has no rule about who may act and reads no
// role. A press sends one request per step and never retries by itself. "Recorded" and "decided" are said only from the re-read,
// never from the 201. Sending, the press lock and the uncertain lock are useWorkCommand's; a 403 never shows the server's reason.
import { useEffect, useMemo, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';
import { Callout, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand, WORK_COMMAND_TEXT, type CommandNotice } from '@/features/workspace/useWorkCommand';

import { recordEvidence } from './ledgerSourceApi';
import { evidenceBody, IDS, TEXT, type Readback, type State } from './labels';
import { ObserveFormView } from './ObserveForm';
import { ReviewFormView } from './ReviewForm';

/** The words for a failed step 1 (the evidence record): the same words the shared sender uses for the same answers. */
function evidenceNotice(error: ApiError): CommandNotice | 'access' | 'stale' {
  switch (error.kind) {
    case 'unauthenticated':
    case 'not_found':
      return 'access';
    case 'forbidden':
      return { kind: 'error', text: 'You can’t do this.' };
    case 'csrf':
      return { kind: 'error', text: WORK_COMMAND_TEXT.csrf };
    case 'stale':
      return 'stale';
    case 'invalid':
      return { kind: 'error', text: error.message, ...(error.fields[0] ? { detail: error.fields[0].message } : {}) };
    case 'rate_limited':
    case 'read_limited':
      return { kind: 'error', text: WORK_COMMAND_TEXT.shortly };
    case 'bad_request':
    case 'too_large':
    case 'unsupported':
      return { kind: 'error', text: error.message };
    default:
      return { kind: 'error', text: error.status === 503 ? WORK_COMMAND_TEXT.shortly : TEXT.uncertain };
  }
}

/** The panel's sending and its words, drawn by the form page here and by the station page (finance/ledger-stations). */
export function useLedgerWrites({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  // a new object for every read, so the shared sender sees a read land; its revision is the read's, not the work item's
  const item = useMemo(() => ({ revision: readback.expected_revision, workId: ctx.workId }), [readback, ctx.workId]);
  const send = useWorkCommand({ item, reload, onAccessLost });
  const [local, setLocal] = useState<CommandNotice | null>(null);
  const [starting, setStarting] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const working = useRef(false);
  // the evidence made by step 1, kept for a retry of step 2 while the case has not moved
  const kept = useRef<{ id: number; caseRevision: number } | null>(null);
  // what a press that was accepted is waiting to see in the re-read
  const awaiting = useRef<{ what: 'observe' | 'review'; revision: number } | null>(null);
  // bumped when a press is accepted, so a re-read that landed first is still looked at
  const [accepted, setAccepted] = useState(0);
  const [lastId, setLastId] = useState<string>(IDS.observe);

  const observe = commands.find((c) => c.id === IDS.observe);
  const review = commands.find((c) => c.id === IDS.review);
  const confirmMonth = commands.find((c) => c.id === IDS.confirmMonth);

  useEffect(() => {
    const wait = awaiting.current;
    if (!wait || readback.expected_revision === wait.revision) return;
    awaiting.current = null;
    if (wait.what === 'observe' && readback.observation !== null) {
      kept.current = null;
      setDone(TEXT.recorded);
      setResetKey((n) => n + 1);
    }
    if (wait.what === 'review' && readback.latest_decision !== null) {
      setDone(TEXT.decided);
      setResetKey((n) => n + 1);
    }
  }, [readback, accepted]);
  useToastWhen(done);

  async function recordObservation(state: State, file: File | null) {
    if (!observe || working.current || send.busy) return;
    working.current = true;
    setStarting(true);
    setLastId(IDS.observe);
    setLocal(null);
    setDone(null);
    try {
      let evidence = kept.current?.caseRevision === readback.case_revision ? kept.current.id : null;
      if (evidence === null) {
        try {
          evidence = await recordEvidence(ctx.caseId, evidenceBody(readback, state, new Date()));
          kept.current = { id: evidence, caseRevision: readback.case_revision };
        } catch (caught) {
          const error = caught instanceof ApiError ? caught : networkError();
          const said = evidenceNotice(error);
          if (said === 'access') onAccessLost(error);
          else if (said === 'stale') {
            await reload();
            setLocal({ kind: 'error', text: WORK_COMMAND_TEXT.changed });
          } else {
            setLocal(said);
            if (error.kind === 'forbidden') await reload();
          }
          return;
        }
      }
      const outcome = await send.run(observe, { lineage_id: readback.lineage_id, evidence_id: evidence, outcome: state, file });
      if (outcome === 'sent') {
        awaiting.current = { what: 'observe', revision: readback.expected_revision };
        setAccepted((n) => n + 1);
      }
    } finally {
      working.current = false;
      setStarting(false);
    }
  }

  /** Chidi's own reading of the month is confirmed as it is: nothing is typed and no proof file is attached. */
  async function confirmReading() {
    if (!confirmMonth || working.current || send.busy) return;
    working.current = true;
    setStarting(true);
    setLastId(IDS.confirmMonth);
    setLocal(null);
    setDone(null);
    try {
      const outcome = await send.run(confirmMonth, {});
      if (outcome === 'sent') {
        awaiting.current = { what: 'observe', revision: readback.expected_revision };
        setAccepted((n) => n + 1);
      }
    } finally {
      working.current = false;
      setStarting(false);
    }
  }

  async function decide(verdict: 'approve' | 'reject', evidenceId: number, reason: string) {
    if (!review || readback.check_id === null) return;
    setLastId(IDS.review);
    setLocal(null);
    setDone(null);
    const outcome = await send.run(review, { check_id: readback.check_id, evidence_id: evidenceId, verdict, reason });
    if (outcome === 'sent') {
      awaiting.current = { what: 'review', revision: readback.expected_revision };
      setAccepted((n) => n + 1);
    }
  }

  const shown = local ?? (send.notice?.kind === 'error' ? send.notice : null);
  // only a press that was not answered keeps the observation words; every other answer uses the shared words
  const text = shown && shown.text === WORK_COMMAND_TEXT.uncertain && (lastId === IDS.observe || lastId === IDS.confirmMonth) ? TEXT.uncertain : shown?.text;
  const detail = shown && shown.text !== 'You can’t do this.' ? shown.detail : undefined;
  const lockedAny = [IDS.observe, IDS.review, IDS.confirmMonth].some((id) => send.lockedReason(id) !== null);
  const idle = !send.busy && !starting;

  return { observe, review, confirmMonth, confirmReading, send, starting, idle, lockedAny, shown, text, detail, resetKey, recordObservation, decide };
}

export function LedgerSourcePanel(props: LineActionsProps<Readback>) {
  const { readback, ctx } = props;
  const { observe, review, send, starting, idle, lockedAny, shown, text, detail, resetKey, recordObservation, decide } = useLedgerWrites(props);
  return (
    <div className="wr-actions">
      {readback.has_attachment && readback.check_id !== null && (
        <p className="wr-line">
          <a className="psl-link cmp-target" href={`/api/v1/work/${ctx.workId}/incumbent-reference/observations/${readback.check_id}`}>
            {TEXT.proofLink}
          </a>
        </p>
      )}
      {observe && (
        <ObserveFormView
          key={`observe-${resetKey}`}
          readback={readback}
          command={observe}
          idle={idle}
          busy={starting || send.pending === IDS.observe}
          lock={send.lockedReason(IDS.observe) ?? (lockedAny ? WORK_COMMAND_TEXT.lockedBeside : null)}
          onRecord={(state, file) => void recordObservation(state, file)}
        />
      )}
      {review && (
        <ReviewFormView
          key={`review-${resetKey}`}
          readback={readback}
          command={review}
          idle={idle}
          pending={send.pending === IDS.review}
          lock={send.lockedReason(IDS.review) ?? (lockedAny ? WORK_COMMAND_TEXT.lockedBeside : null)}
          onDecide={(verdict, evidenceId, reason) => void decide(verdict, evidenceId, reason)}
        />
      )}
      {shown && (
        <Callout kind="problem">
          {text}
          {detail && <> {detail}</>}
        </Callout>
      )}
    </div>
  );
}

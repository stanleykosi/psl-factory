'use client';

// F-104B: the two-call writes (propose, review). One press makes the evidence, re-reads for the current case revision, then posts the
// resolution. Rules: one press at a time per card (a ref, so a re-read never clears it); no automatic retry; the evidence made by
// step 1 is kept and reused by a retry after a definite refusal, and made again after a 409 or a changed claim list; a dropped
// connection or a 5xx on step 2 is uncertain: re-read, and if the result is not there lock the card until the case revision moves.
// "Done" is told only from the re-read. A 403 shows its server words only where the caller says so (the independent-reviewer rule).
import { useCallback, useRef, useState } from 'react';

import { ApiError, networkError } from '@/api/errors';
import type { ResolutionEvidenceBody, ResolutionProposeBody, ResolutionReviewBody } from '@/api/types';
import { WORK_COMMAND_TEXT } from '@/features/workspace/useWorkCommand';

import { TEXT } from './labels';
import { makeEvidence, postResolution, readResolutions } from './resolutionApi';
import { claimsKey, evidenceBody, type Resolutions } from './resolutionModel';

export type Notice = { text: string; detail?: string };

export type Plan = {
  /** The card: 'propose' or `review-${id}`. */
  key: string;
  kind: ResolutionEvidenceBody['kind'];
  /** The person's own words; it becomes the evidence. */
  text: string;
  /** What the page showed when it was pressed. */
  before: Resolutions;
  build(fresh: Resolutions, evidenceId: number): ResolutionProposeBody | ResolutionReviewBody;
  /** True when the re-read shows the result; `created` is the 201's id, or null when the answer was lost. */
  landed(after: Resolutions, fresh: Resolutions, created: number | null): boolean;
  /** Said (as a toast) only when `landed`. */
  done: string;
  /** Show the server's words on a 403 (the independent-reviewer rule). */
  showForbidden: boolean;
};

type Args = {
  caseId: string;
  /** Re-reads the resolutions into the page; resolves to the data, or null when the read failed. */
  load: () => Promise<Resolutions | null>;
  /** Re-reads the incumbent-reference panel and the work item. */
  reload: () => Promise<unknown>;
  onAccessLost: (error: ApiError) => void;
};

export function useResolutionWrites({ caseId, load, reload, onAccessLost }: Args) {
  const working = useRef(new Set<string>());
  const kept = useRef(new Map<string, { id: number; text: string; claims: string }>());
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [notices, setNotices] = useState<Record<string, Notice | null>>({});
  // key -> the case revision a lost answer was left at; locked while the page still shows that revision
  const [locks, setLocks] = useState<Record<string, number>>({});
  const [resets, setResets] = useState<Record<string, number>>({});
  const [done, setDone] = useState<string | null>(null);

  const say = (key: string, notice: Notice | null) => setNotices((n) => ({ ...n, [key]: notice }));
  const setWorking = (key: string, on: boolean) => {
    if (on) working.current.add(key);
    else working.current.delete(key);
    setBusy(new Set(working.current));
  };

  const run = useCallback(
    async (plan: Plan) => {
      const { key } = plan;
      if (working.current.has(key)) return;
      setWorking(key, true);
      say(key, null);
      setDone(null);
      /** Says why a step failed; true when the failure left the result unknown (a lost answer or a 5xx). */
      const fail = async (error: ApiError): Promise<void> => {
        switch (error.kind) {
          case 'unauthenticated':
          case 'not_found':
            onAccessLost(error);
            return;
          case 'forbidden':
            say(key, { text: 'You can’t do this.', ...(plan.showForbidden ? { detail: error.message } : {}) });
            await load();
            return;
          case 'csrf':
            say(key, { text: WORK_COMMAND_TEXT.csrf });
            return;
          case 'stale':
            kept.current.delete(key);
            await Promise.all([load(), reload()]);
            say(key, { text: WORK_COMMAND_TEXT.changed });
            return;
          case 'invalid':
            say(key, { text: error.message, ...(error.fields[0] ? { detail: error.fields[0].message } : {}) });
            await load();
            return;
          case 'rate_limited':
          case 'read_limited':
            say(key, { text: TEXT.shortly });
            return;
          case 'bad_request':
          case 'too_large':
          case 'unsupported':
            say(key, { text: error.message });
            return;
          default:
            say(key, { text: error.status === 503 ? TEXT.shortly : TEXT.uncertain });
        }
      };
      const unknown = (error: ApiError) => error.kind === 'network' || (error.kind === 'server' && error.status !== 503);
      try {
        // step 1: the evidence, unless an earlier press made it for these words and this claim list
        const claims = claimsKey(plan.before);
        const earlier = kept.current.get(key);
        let evidenceId: number;
        if (earlier && earlier.text === plan.text && earlier.claims === claims) evidenceId = earlier.id;
        else {
          try {
            evidenceId = await makeEvidence(caseId, evidenceBody(plan.kind, plan.before.case_revision, plan.text));
            kept.current.set(key, { id: evidenceId, text: plan.text, claims });
          } catch (caught) {
            await fail(caught instanceof ApiError ? caught : networkError());
            return;
          }
        }
        // step 2: the current case revision (and, for a proposal, the latest packet of the chosen reference)
        let fresh: Resolutions;
        try {
          fresh = await readResolutions(caseId);
        } catch (caught) {
          await fail(caught instanceof ApiError ? caught : networkError());
          return;
        }
        // step 3: the resolution
        let created: number | null = null;
        let lost = false;
        try {
          created = (await postResolution(caseId, plan.build(fresh, evidenceId))).id;
        } catch (caught) {
          const error = caught instanceof ApiError ? caught : networkError();
          if (!unknown(error)) {
            await fail(error);
            return;
          }
          lost = true;
        }
        const [after] = await Promise.all([load(), reload()]);
        if (after && plan.landed(after, fresh, lost ? null : created)) {
          kept.current.delete(key);
          setResets((r) => ({ ...r, [key]: (r[key] ?? 0) + 1 }));
          setDone(plan.done);
          return;
        }
        // it may or may not have happened: nothing more is sent until the case revision moves
        setLocks((l) => ({ ...l, [key]: (after ?? fresh).case_revision }));
        say(key, { text: TEXT.uncertain });
      } finally {
        setWorking(key, false);
      }
    },
    [caseId, load, reload, onAccessLost],
  );

  return {
    run,
    done,
    isBusy: (key: string) => busy.has(key),
    notice: (key: string) => notices[key] ?? null,
    /** Why the card is locked: a lost answer left it at the case revision the page still shows. */
    locked: (key: string, caseRevision: number) => (locks[key] === caseRevision ? WORK_COMMAND_TEXT.lockedBeside : null),
    resetKey: (key: string) => resets[key] ?? 0,
  };
}

'use client';

// F-100: the reminder read and its two writes. A write happens only from a press: no timer, effect or loop here sends. One write
// at a time (the shared scoped lock, so it survives the page being left and re-opened). A write whose result is unknown (the
// answer was lost, or the server failed) locks that action until a re-read shows a newer revision; a send is never repeated.
// Success is said only from the re-read (outcomeText), never from the 200 or 201.
import { useCallback, useEffect, useRef, useState } from 'react';

import { call, csrfHeader, liveApi, refreshSession } from '@/api/client';
import { ApiError, errorFromResponse, networkError, UNEXPECTED_MESSAGE } from '@/api/errors';
import { readStamp, useScopedWriteLock } from '@/features/workspace/useWriteLock';

import { outcomeText, TEXT } from './model';
import type { ActionBody, DraftBody, Reminder } from './types';

export type ReminderState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; body: Reminder; at: number };
export type Notice = { kind: 'success' | 'error'; text: string; fields?: { name: string; message: string }[] };
export type Outcome = 'sent' | 'refused' | 'unknown' | 'skipped';

const asApiError = (error: unknown) => (error instanceof ApiError ? error : networkError());

/** A 200 missing a field the page reads is not a reminder. */
function checked(data: Reminder) {
  if (!Array.isArray(data?.history) || typeof data.balance !== 'object' || data.balance === null || !Array.isArray(data.attachments) || !Array.isArray(data.receipt_proofs)) {
    throw new ApiError(200, 'server', 'unexpected_response', UNEXPECTED_MESSAGE);
  }
  return data;
}

/** Actions that send nothing to the client: an unknown result does not lock them. */
const LOOKUPS = new Set(['check_mailbox']);

export function useReminder(caseId: string, issueId: number) {
  const [state, setState] = useState<ReminderState>({ status: 'loading' });
  const [notice, setNotice] = useState<Notice | null>(null);
  const seq = useRef(0);
  const { pending, locked, unread, begin, end, lock, setUnread } = useScopedWriteLock(`reminder:${caseId}:${issueId}`);
  const body = state.status === 'ready' ? state.body : null;
  const latest = useRef(body);
  useEffect(() => {
    latest.current = body;
  });

  const params = { path: { case_id: caseId, issue_id: issueId }, ...csrfHeader };

  /** Reads the reminder; resolves to it, or null when the read failed (the error is then the page state when it is access or sign-in). */
  const read = useCallback(async (): Promise<Reminder | null> => {
    const mine = ++seq.current;
    try {
      const fresh = checked(await call(liveApi.GET('/api/v1/projects/{case_id}/invoices/{issue_id}/reminder', { params: { path: { case_id: caseId, issue_id: issueId } } })));
      if (mine === seq.current) setState({ status: 'ready', body: fresh, at: Date.now() });
      return fresh;
    } catch (error) {
      const e = asApiError(error);
      // no access, gone or signed out: nothing from the earlier read stays on screen
      if (mine === seq.current && (e.kind === 'forbidden' || e.kind === 'not_found' || e.kind === 'unauthenticated' || latest.current === null)) setState({ status: 'error', error: e });
      return null;
    }
  }, [caseId, issueId]);

  useEffect(() => {
    // The effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void read();
  }, [read]);

  const retry = () => {
    setState({ status: 'loading' });
    void read();
  };

  const lockKey = (id: string, revision: number | null) => `${id}@${revision}`;
  const revision = body && Number.isInteger(body.revision) ? body.revision : null;
  const busy = pending !== null || (unread !== null && body !== null && unread === readStamp(body));
  const lockedReason = (id: string) => (locked.has(lockKey(id, revision)) ? TEXT.uncertain : null);

  /** One write. `id` names it for the lock ("send:12", "set_aside:12", "draft"); `post` makes the request and resolves to the status. */
  const write = useCallback(
    async (id: string, action: ActionBody['action'] | 'draft', post: () => Promise<{ response: Response; error?: unknown }>): Promise<Outcome> => {
      if (revision === null || busy || locked.has(lockKey(id, revision))) return 'skipped';
      if (!begin(id)) return 'skipped';
      setNotice(null);
      const sentRevision = revision;
      try {
        let result;
        try {
          result = await post();
        } catch (error) {
          throw error instanceof ApiError ? error : networkError();
        }
        if (!result.response.ok) {
          const error = errorFromResponse(result.response.status, result.error);
          if (error.kind === 'csrf') await refreshSession().catch(() => undefined);
          throw error;
        }
        const fresh = await read();
        if (!fresh) {
          setUnread(latest.current);
          setNotice({ kind: 'error', text: 'Sent. We couldn’t reload the reminder; reload the page to see where it stands.' });
          return 'sent';
        }
        if (action === 'draft') {
          setNotice({ kind: 'success', text: 'Draft saved.' });
          return 'sent';
        }
        const told = outcomeText(action, fresh, Date.now());
        // the write was accepted but the read does not show it: it may or may not have happened, so it stays locked
        if (!told.ok) lock(lockKey(id, fresh.revision));
        setNotice({ kind: told.ok ? 'success' : 'error', text: told.text });
        return told.ok ? 'sent' : 'unknown';
      } catch (caught) {
        const error = asApiError(caught);
        switch (error.kind) {
          case 'unauthenticated':
          case 'forbidden':
          case 'not_found':
            setState({ status: 'error', error });
            return 'refused';
          case 'csrf':
            setNotice({ kind: 'error', text: 'Press the button again.' });
            return 'refused';
          case 'stale':
            await read();
            setNotice({ kind: 'error', text: error.message || TEXT.changed });
            return 'refused';
          case 'invalid':
            setNotice({ kind: 'error', text: error.message, fields: error.fields });
            return 'refused';
          case 'rate_limited':
          case 'read_limited':
          case 'bad_request':
          case 'too_large':
          case 'unsupported':
            setNotice({ kind: 'error', text: error.message });
            return 'refused';
          default:
            // network or server (a 503 included: a send may have gone out): re-read to show what did happen, never send again on our own
            if (!LOOKUPS.has(action)) lock(lockKey(id, sentRevision));
            setNotice({ kind: 'error', text: TEXT.uncertain });
            await read();
            return 'unknown';
        }
      } finally {
        end();
      }
    },
    [begin, busy, end, lock, locked, read, revision, setUnread],
  );

  /** Save the draft: the typed text, the attachment and the read's revision. */
  const saveDraft = (draft: DraftBody) =>
    write('draft', 'draft', () => liveApi.POST('/api/v1/projects/{case_id}/invoices/{issue_id}/reminder', { params, body: draft }));

  /** Send, set aside, cancel the schedule, check the mailbox or record delivery. `id` is the action with what it is for. */
  const act = (id: string, action: ActionBody) =>
    write(id, action.action, () => liveApi.POST('/api/v1/projects/{case_id}/invoices/{issue_id}/reminder/actions', { params, body: action }));

  return { state, now: state.status === 'ready' ? state.at : 0, notice, busy, pending, revision, lockedReason, saveDraft, act, retry, clearNotice: () => setNotice(null) };
}

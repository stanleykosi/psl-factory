'use client';

// F-105: the intake page's reads and three writes (submit a trial balance, confirm units, start the line). A write happens only from
// a press, one at a time, never repeated by itself. "Done" is said only when the re-read shows it. A lost answer or a 5xx may have
// happened: the scope stays locked until the re-read lands, and the same key is sent on the next press so the server can answer
// the same work. A definitive answer makes the next press a new attempt with a new key.
import { useCallback, useEffect, useRef, useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { newIdempotencyKey } from '@/features/start-work/intake';

import { failureOf, startBody, submitBody, unitsBody, TEXT, type Failure, type IntakeRead, type SubmitForm, type UnitsForm } from './model';

export type Read = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; data: IntakeRead };
export type Notice = { scope: string; kind: 'success' | 'error'; text: string; fields: Record<string, string> };
/** How a press ended: 'sent' it was accepted, 'refused' it was answered and did not happen, 'unknown' it may have happened, 'skipped' nothing was sent. */
export type Outcome = 'sent' | 'refused' | 'unknown' | 'skipped';

const asError = (error: unknown) => (error instanceof ApiError ? error : networkError());

export function useIntake(caseId: string) {
  const [read, setRead] = useState<Read>({ status: 'loading' });
  const [notice, setNotice] = useState<Notice | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [locked, setLocked] = useState<ReadonlySet<string>>(() => new Set());
  const [signedOut, setSignedOut] = useState(false);
  /** The work a start answered, by source id, so the link stays even before the list shows it. */
  const [started, setStarted] = useState<Record<number, number>>({});
  const writing = useRef(false);
  const latest = useRef<IntakeRead | null>(null);
  const keys = useRef(new Map<string, string>());

  const readOnce = useCallback(() => call(liveApi.GET('/api/v1/projects/{case_id}/accounting-intake', { params: { path: { case_id: caseId } } })), [caseId]);

  /** Re-reads the list; the new list, or null when the read failed (the earlier list stays on screen). */
  const reload = useCallback(async (): Promise<IntakeRead | null> => {
    try {
      const data = await readOnce();
      latest.current = data;
      setRead({ status: 'ready', data });
      return data;
    } catch (error) {
      const e = asError(error);
      if (e.kind === 'unauthenticated') setSignedOut(true);
      setRead((now) => (now.status === 'ready' ? now : { status: 'error', error: e }));
      return null;
    }
  }, [readOnce]);

  useEffect(() => {
    let live = true;
    readOnce().then(
      (data) => {
        if (!live) return;
        latest.current = data;
        setRead({ status: 'ready', data });
      },
      (error) => {
        if (!live) return;
        const e = asError(error);
        if (e.kind === 'unauthenticated') setSignedOut(true);
        setRead({ status: 'error', error: e });
      },
    );
    return () => {
      live = false;
    };
  }, [readOnce]);

  const keyFor = (scope: string) => {
    let key = keys.current.get(scope);
    if (!key) {
      key = newIdempotencyKey();
      keys.current.set(scope, key);
    }
    return key;
  };

  async function write<T>(scope: string, send: (caseRevision: number, key: string) => Promise<T>, confirm: (result: T, fresh: IntakeRead) => string | null, failureWords?: { changed?: string; csrf?: string }): Promise<Outcome> {
    const revision = latest.current?.case_revision;
    if (writing.current || locked.has(scope) || revision === undefined) return 'skipped';
    writing.current = true;
    setPending(scope);
    setNotice(null);
    try {
      let result: T;
      try {
        result = await send(revision, keyFor(scope));
      } catch (caught) {
        const error = asError(caught);
        const failure: Failure = failureOf(error, failureWords?.changed, failureWords?.csrf);
        if (failure.kind === 'signed_out') {
          setSignedOut(true);
          return 'refused';
        }
        if (failure.kind === 'uncertain') {
          // it may exist: keep the key, hold the scope until the re-read shows what is there
          setLocked((now) => new Set(now).add(scope));
          setNotice({ scope, kind: 'error', text: failure.text, fields: {} });
          if (await reload()) setLocked((now) => new Set([...now].filter((s) => s !== scope)));
          return 'unknown';
        }
        keys.current.delete(scope);
        setNotice({ scope, kind: 'error', text: failure.text, fields: failure.fields });
        if (failure.kind === 'changed' || failure.kind === 'invalid') await reload();
        return 'refused';
      }
      keys.current.delete(scope);
      const fresh = await reload();
      if (!fresh) setNotice({ scope, kind: 'error', text: 'Sent. We couldn’t reload the list; reload the page to see it.', fields: {} });
      else {
        const done = confirm(result, fresh);
        setNotice({ scope, kind: done ? 'success' : 'error', text: done ?? 'Sent, but it isn’t in the list yet. Check the page before trying again.', fields: {} });
      }
      return 'sent';
    } finally {
      writing.current = false;
      setPending(null);
    }
  }

  const submit = (form: SubmitForm) =>
    write(
      'submit',
      async (rev, key) => {
        const body = submitBody(form, rev, key);
        if (!body) throw new ApiError(0, 'invalid', 'refused_before_sending', 'Check the form and try again.');
        return call(liveApi.POST('/api/v1/projects/{case_id}/accounting-intake', { params: { path: { case_id: caseId }, ...csrfHeader }, body }));
      },
      (made, fresh) => (fresh.submissions.some((s) => s.id === made.id) ? 'Submitted.' : null),
    );

  /** API 1.27: records the uploaded file as the evidence a submission cites. One press, one request; the id is given back only when the re-read lists it. */
  const recordFile = async (uploadId: number): Promise<{ outcome: Outcome; evidenceId: number | null }> => {
    let evidenceId: number | null = null;
    const outcome = await write(
      'file',
      (rev) => call(liveApi.POST('/api/v1/projects/{case_id}/accounting-intake/files', { params: { path: { case_id: caseId }, ...csrfHeader }, body: { case_revision: rev, upload_id: uploadId } })),
      (made, fresh) => {
        const listed = fresh.extracts.some((e) => e.id === made.evidence_id);
        evidenceId = listed ? made.evidence_id : null;
        return listed ? 'The file is recorded as evidence.' : null;
      },
      { changed: TEXT.changedTry, csrf: TEXT.csrfPress },
    );
    return { outcome, evidenceId };
  };

  const confirmUnits = (receiptId: number, form: UnitsForm) =>
    write(
      `units-${receiptId}`,
      (rev) => call(liveApi.POST('/api/v1/projects/{case_id}/accounting-intake/{receipt_id}', { params: { path: { case_id: caseId, receipt_id: receiptId }, ...csrfHeader }, body: unitsBody(form, rev) })),
      (made, fresh) => (fresh.submissions.some((s) => s.id === made.id) ? 'Units confirmed. This is a new submission.' : null),
      { changed: TEXT.changedTry, csrf: TEXT.csrfPress },
    );

  const startLine = (sourceId: number, reference: string) =>
    write(
      `start-${sourceId}`,
      async (rev, key) => {
        const made = await call(liveApi.POST('/api/v1/work', { params: csrfHeader, body: startBody(caseId, rev, key, reference, sourceId) }));
        setStarted((now) => ({ ...now, [sourceId]: made.work_id }));
        return made;
      },
      (made, fresh) => (fresh.submissions.some((s) => s.work_id === made.work_id) ? 'Started.' : null),
      { changed: TEXT.changedTry, csrf: TEXT.csrfPress },
    );

  return { read, notice, pending, locked, signedOut, started, reload, submit, recordFile, confirmUnits, startLine, clearNotice: () => setNotice(null) };
}

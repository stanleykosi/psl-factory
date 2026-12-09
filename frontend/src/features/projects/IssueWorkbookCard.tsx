'use client';

// The top of the project's Issues tab: the linked Microsoft 365 workbook (or none), with Check now, Change and Link a workbook, and
// Upload a copy beside them. The Microsoft credential is PSL's server configuration; this card never asks for one.
import { useCallback, useEffect, useRef, useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, Callout, Drawer, TextField, useIsPhone } from '@/components';

import { cardOf, MISSING_CONNECTION, type WorkbookRead } from './issueWorkbook';

import '@/features/start-work/start-work.css';

const PATH = '/api/v1/projects/{case_id}/issues/workbook' as const;

function useWorkbook(caseId: string) {
  const [read, setRead] = useState<WorkbookRead | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const load = useCallback(async () => {
    try {
      setRead(await call(liveApi.GET(PATH, { params: { path: { case_id: caseId } } })));
    } catch {
      setRead(null);
    }
  }, [caseId]);
  useEffect(() => {
    // One read per opening of the tab; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  return { read, busy, setBusy, problem, setProblem, load, setRead };
}

function LinkDrawer({ caseId, onClose, onLinked }: { caseId: string; onClose: () => void; onLinked: (read: WorkbookRead) => void }) {
  const phone = useIsPhone();
  const [url, setUrl] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!url.trim()) return setMessage('Paste the workbook’s share link to continue.');
    setBusy(true);
    setMessage('');
    try {
      const sent = await call(liveApi.GET('/api/v1/projects/{case_id}/issues', { params: { path: { case_id: caseId } } }));
      const read = await call(liveApi.POST(PATH, { params: { path: { case_id: caseId }, ...csrfHeader }, body: { case_revision: sent.case_revision, share_url: url.trim() } }));
      onLinked(read);
    } catch (thrown) {
      const error = thrown instanceof ApiError ? thrown : networkError();
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer keepTop title="Link a workbook" onClose={onClose} footer={
      <>
        {!phone && <Button kind="secondary" onClick={onClose}>Cancel</Button>}
        <Button kind="start" size={phone ? 'lg' : 'md'} block={phone} busy={busy} busyLabel="Linking…" onClick={() => void submit()}>Link workbook</Button>
      </>
    }>
      <div className="sw-body sw-stack">
        <p>Paste the Microsoft 365 share link of this project’s issue workbook. PSL reads it with its own connection; nothing is written back.</p>
        <TextField id="wb-link" label="Share link" phone={phone} value={url} error={message || undefined} onChange={(e) => setUrl(e.target.value)} />
      </div>
    </Drawer>
  );
}

export function IssueWorkbookCard({ caseId, onUpload, reloadList }: { caseId: string; onUpload: () => void; reloadList: () => Promise<void> }) {
  const phone = useIsPhone();
  const { read, busy, setBusy, problem, setProblem, setRead } = useWorkbook(caseId);
  const [linking, setLinking] = useState(false);
  const linkRef = useRef<HTMLButtonElement>(null);
  if (!read) return null;
  const card = cardOf(read);
  const size = phone ? 'lg' : 'sm';
  const checkNow = async () => {
    setBusy(true);
    setProblem('');
    try {
      const sent = await call(liveApi.GET('/api/v1/projects/{case_id}/issues', { params: { path: { case_id: caseId } } }));
      setRead(await call(liveApi.POST('/api/v1/projects/{case_id}/issues/workbook/check', { params: { path: { case_id: caseId }, ...csrfHeader }, body: { case_revision: sent.case_revision } })));
      await reloadList();
    } catch (thrown) {
      setProblem((thrown instanceof ApiError ? thrown : networkError()).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="ptabs__workbook" aria-label="Issue workbook">
      {card.kind === 'linked' && (
        <>
          <p>
            <strong>Linked to {card.name}</strong> · checked {card.checked}
          </p>
          {card.problem && <Callout kind="warning" announce={false}>The last read did not work: {card.problem}</Callout>}
          <div className="ptabs__record">
            <Button kind="secondary" size={size} busy={busy} busyLabel="Checking…" onClick={() => void checkNow()}>Check now</Button>
            {read.can_link && <Button ref={linkRef} kind="secondary" size={size} onClick={() => setLinking(true)}>Change</Button>}
            <Button kind="secondary" size={size} onClick={onUpload}>Upload a copy</Button>
            <a href={`/api/v1/projects/${encodeURIComponent(caseId)}/issues/template`} download>Download template (.xlsx)</a>
          </div>
        </>
      )}
      {card.kind !== 'linked' && (
        <>
          <p><strong>No workbook linked</strong></p>
          {card.kind === 'missing_connection' && <p className="psl-hint">{MISSING_CONNECTION}</p>}
          <div className="ptabs__record">
            <Button ref={linkRef} kind="secondary" size={size} disabled={card.kind === 'missing_connection' || !read.can_link} onClick={() => setLinking(true)}>Link a workbook</Button>
            <Button kind="secondary" size={size} onClick={onUpload}>Upload a copy</Button>
            <a href={`/api/v1/projects/${encodeURIComponent(caseId)}/issues/template`} download>Download template (.xlsx)</a>
          </div>
          {card.kind === 'not_linked' && !card.canLink && <p className="psl-hint">Only this project’s PM or a PMO lead links a workbook.</p>}
        </>
      )}
      {problem && <Callout kind="problem">{problem}</Callout>}
      {linking && <LinkDrawer caseId={caseId} onClose={() => { setLinking(false); requestAnimationFrame(() => linkRef.current?.focus()); }} onLinked={(next) => { setRead(next); setLinking(false); void reloadList(); }} />}
    </section>
  );
}

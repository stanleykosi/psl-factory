'use client';

import { useCallback, useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { operations } from '@/api/live-schema';
import { Button, Callout, Drawer, ErrorState, FileUpload, Loading, Select, TextField, useIsPhone, type FileState } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { isIssuesRead, type IssuesRead } from './recordIssue';
import { importIssueWorkbook } from './useRecordIssue';

import '@/features/response/response.css';
import '@/features/start-work/start-work.css';

type ImportResult = operations['issues_import_workbook']['responses'][201]['content']['application/json'];
type View =
  | { kind: 'loading' }
  | { kind: 'error' }
  | { kind: 'lost'; why: 'unauthenticated' | 'forbidden' | 'not_found'; message: string }
  | { kind: 'ready'; data: IssuesRead }
  | { kind: 'done'; result: ImportResult };

const FORM_ID = 'import-issue-workbook-form';
const MAX_XLSX_BYTES = 25 * 1024 * 1024;

export function ImportIssueWorkbookDrawer({ caseId, reloadList, onClose, pathname }: {
  caseId: string;
  reloadList: () => Promise<void>;
  onClose: () => void;
  pathname: string;
}) {
  const phone = useIsPhone();
  const [view, setView] = useState<View>({ kind: 'loading' });
  const [owner, setOwner] = useState<string | undefined>(undefined);
  const [projectRef, setProjectRef] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await call(liveApi.GET('/api/v1/projects/{case_id}/issues', { params: { path: { case_id: caseId } } }));
      if (!isIssuesRead(data)) throw new Error('Unexpected response.');
      setView({ kind: 'ready', data });
    } catch (thrown) {
      const e = thrown instanceof ApiError ? thrown : networkError();
      if (e.kind === 'unauthenticated') setView({ kind: 'lost', why: 'unauthenticated', message: e.message });
      else if (e.kind === 'forbidden') setView({ kind: 'lost', why: 'forbidden', message: e.message || 'Your role does not allow importing issues here.' });
      else if (e.kind === 'not_found') setView({ kind: 'lost', why: 'not_found', message: 'This project is unavailable.' });
      else setView({ kind: 'error' });
    }
  }, [caseId]);

  useEffect(() => {
    // One read per opening; the effect only starts the async request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const closeButton = <Button kind="secondary" onClick={onClose}>Close</Button>;
  const fileState: FileState = file
    ? { status: 'uploaded', name: file.name, size: file.size }
    : { status: 'empty' };

  let body;
  let footer;
  if (view.kind === 'lost' && view.why === 'unauthenticated') {
    body = <SignedOutState pathname={pathname} />;
  } else if (view.kind === 'lost') {
    body = <><Callout kind="problem" announce={false}>{view.message}</Callout>{closeButton}</>;
  } else if (view.kind === 'error') {
    body = <ErrorState title="We couldn’t load the project owners for import." onRetry={() => { setView({ kind: 'loading' }); void load(); }} />;
  } else if (view.kind === 'loading') {
    body = <Loading>Loading…</Loading>;
  } else if (view.kind === 'done') {
    const r = view.result;
    body = (
      <div role="status" className="sw-stack">
        <p><strong>Imported {r.filename}</strong></p>
        <p>
          Created {r.created}, updated {r.updated}, skipped {r.skipped}
          {r.screenshots_imported > 0 ? `, screenshots stored: ${r.screenshots_imported}` : ''}.
        </p>
        {r.sheets.length > 0 && (
          <ul>
            {r.sheets.map((s) => <li key={s.sheet}>{s.sheet}: {s.rows} {s.rows === 1 ? 'issue' : 'issues'}</li>)}
          </ul>
        )}
        {closeButton}
      </div>
    );
  } else {
    const { data } = view;
    if (data.owners.length === 0) {
      body = <><p>No project owner is configured yet, so workbook issues cannot be imported.</p>{closeButton}</>;
    } else {
      body = (
        <form
          id={FORM_ID}
          className="sw-stack"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (busy) return;
            if (!owner) { setError('Choose the default responsible owner for imported issues.'); return; }
            if (!file) { setError('Choose a .xlsx issue tracker workbook to upload.'); return; }
            setBusy(true);
            setError('');
            void importIssueWorkbook(caseId, data.case_revision, Number.parseInt(owner, 10), file, projectRef)
              .then(async (result) => {
                setView({ kind: 'done', result });
                await reloadList();
              })
              .catch((thrown) => {
                const e = thrown instanceof ApiError ? thrown : networkError();
                setError(e.message || 'Could not import the workbook.');
              })
              .finally(() => setBusy(false));
          }}
        >
          <p>Upload a PSL Issue &amp; Incident Tracker workbook (<code>.xlsx</code>). Embedded cell screenshots, multiple module tabs, and optional Jira tickets are mapped automatically.</p>
          <p>
            <a href={`/api/v1/projects/${encodeURIComponent(caseId)}/issues/template`} download>
              Download blank PSL Excel template (.xlsx)
            </a>
          </p>
          {error && <Callout kind="problem">{error}</Callout>}
          <Select
            id="iiw-owner"
            label="Default responsible owner"
            options={data.owners.map((o) => ({ value: String(o.id), label: o.name }))}
            value={owner}
            placeholder="Choose an owner"
            disabled={busy}
            onChange={(value) => { setOwner(value); setError(''); }}
          />
          <TextField
            id="iiw-project"
            label="Project column value (optional)"
            optional
            phone={phone}
            value={projectRef}
            readOnly={busy}
            onChange={(e) => setProjectRef(e.target.value)}
            hint="Leave blank for a single-project workbook; fill only if the workbook has a Project column for multiple clients"
          />
          <FileUpload
            label="Excel workbook (.xlsx)"
            accept={['.xlsx']}
            maxBytes={MAX_XLSX_BYTES}
            state={fileState}
            pending={busy}
            disabledReason={busy ? 'Importing workbook…' : undefined}
            onFile={(chosen) => { setFile(chosen); setError(''); }}
            onRemove={() => setFile(null)}
          />
        </form>
      );
      footer = (
        <>
          {!phone && <Button kind="secondary" onClick={onClose}>Cancel</Button>}
          <Button type="submit" form={FORM_ID} kind="start" size={phone ? 'lg' : 'md'} block={phone} busy={busy} busyLabel="Importing…">
            Import workbook
          </Button>
        </>
      );
    }
  }

  return (
    <Drawer keepTop title="Import Excel issue tracker" onClose={onClose} footer={footer}>
      <div className="sw-body">{body}</div>
    </Drawer>
  );
}

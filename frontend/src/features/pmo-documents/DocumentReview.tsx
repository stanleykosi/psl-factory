'use client';

import { useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { operations } from '@/api/live-schema';
import { Button, FileUpload } from '@/components';
import { uploadErrorMessage } from '@/features/workspace/evidence';
import { readStamp, useScopedWriteLock } from '@/features/workspace/useWriteLock';

type ChangeCheckRead = Pick<operations['changes_detail']['responses'][200]['content']['application/json'],
  'case_revision' | 'change_version_id' | 'can_upload_document_check' | 'document_checks'>;
type Checks = ChangeCheckRead['document_checks'];
type Reload = () => Promise<unknown> | void;

// A receipt and the subsequent read are different outcomes. Keep a hold across
// panel remounts, without keeping the private file or its name in the lock.
const saved = { message: 'File saved. Refresh the work to see it before uploading another file.' };
const unconfirmed = { message: 'We could not confirm the upload. Refresh the work and check the files before trying again.' };
const stale = { message: 'This work has changed. Refresh it before attaching a file.' };
const holds = [saved, unconfirmed, stale];

export function DocumentUpload({ label, scope, upload, reload }: {
  label: string; scope: string; upload: (file: File) => Promise<void>; reload: Reload;
}) {
  const { begin, end, pending, unread, setUnread } = useScopedWriteLock(`pmo-upload:${scope}`);
  const [uploading, setUploading] = useState<string>();
  const [error, setError] = useState<string>();
  const refresh = async (hold: object) => {
    try {
      if (await reload()) {
        setUnread(null);
        return;
      }
    } catch {
      // A read error cannot change the outcome of a write.
    }
    setUnread(hold);
  };
  const held = unread ? holds.find((item) => readStamp(item) === unread) : undefined;
  if (held) {
    return (
      <div className="wr-block">
        <p className="wr-line" role="alert">{held.message}</p>
        <Button kind="secondary" busy={pending !== null} busyLabel="Refreshing…" onClick={() => {
          if (begin('refresh')) void refresh(held).finally(end);
        }}>Refresh work</Button>
      </div>
    );
  }
  const send = async (file: File) => {
    if (!begin('upload')) return;
    setUploading(file.name);
    setError(undefined);
    try {
      await upload(file);
      await refresh(saved);
    } catch (problem) {
      if (!(problem instanceof ApiError) || problem.kind === 'network' || problem.kind === 'server') {
        setUnread(unconfirmed);
      } else if (problem.kind === 'stale') {
        setUnread(stale);
      } else {
        setError(uploadErrorMessage(problem));
      }
    } finally {
      setUploading(undefined);
      end();
    }
  };

  return <FileUpload label={label} accept={['.pdf', '.docx']} maxBytes={5 * 1024 * 1024}
    pending={pending !== null} state={uploading ? { status: 'uploading', name: uploading } : undefined}
    onFile={(file) => void send(file)} onRemove={() => setError(undefined)} error={error} />;
}

export function DocumentReview({ checks = [], reload }: { checks?: Checks; reload: Reload }) {
  if (!checks.length) return null;
  const pending = checks.some(({ status }) => status === 'queued' || status === 'running');
  return (
    <section className="wr-block" aria-label="Tola’s document check">
      <h3 className="wr-head">Tola’s document check</h3>
      <p className="wr-line">Check the original documents before you decide. This comparison cannot approve a change or verify a signature.</p>
      {checks.map((check) => (
        <div key={check.id}>
          <h4 className="wr-sub">{check.name}</h4>
          <p className="wr-line" role="status">{check.message}</p>
          {check.findings.map((finding, index) => (
            <details key={index}>
              <summary>{finding.difference}</summary>
              <p className="wr-line">{finding.why}</p>
              <dl>
                <dt>{finding.upload.location} in the upload</dt>
                <dd>{finding.upload.excerpt}</dd>
                <dt>{finding.approved.location}</dt>
                <dd>{finding.approved.excerpt}</dd>
              </dl>
            </details>
          ))}
        </div>
      ))}
      {pending && <Button kind="secondary" onClick={() => void reload()}>Refresh document check</Button>}
    </section>
  );
}

export function ChangeDocumentReview({ kind, workId, change, reload, disabled }: {
  kind: 'change' | 'emergency'; workId: number; change: ChangeCheckRead; reload: Reload; disabled: boolean;
}) {
  const upload = async (file: File) => {
    const body = new FormData();
    body.append('file', file);
    body.append('case_revision', String(change.case_revision));
    body.append('change_version_id', String(change.change_version_id));
    const path = kind === 'change'
      ? '/api/v1/work/{work_id}/change/document-check'
      : '/api/v1/work/{work_id}/emergency/document-check';
    await call(liveApi.POST(path, {
      params: { path: { work_id: workId }, header: { 'X-CSRFToken': '' } },
      body: { file: '', case_revision: change.case_revision, change_version_id: change.change_version_id },
      bodySerializer: () => body,
    }));
  };

  return (
    <>
      {change.can_upload_document_check && !disabled && (
        <section className="wr-block" aria-label="Upload a change request for Tola">
          <DocumentUpload label="Upload the change request for Tola to compare" upload={upload}
            scope={`${kind}:${workId}:${change.change_version_id}`} reload={reload} />
        </section>
      )}
      <DocumentReview checks={change.document_checks} reload={reload} />
    </>
  );
}

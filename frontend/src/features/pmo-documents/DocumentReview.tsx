'use client';

import { useState } from 'react';

import { call, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';
import { Button, FileUpload } from '@/components';
import { uploadErrorMessage } from '@/features/workspace/evidence';

type ChangeCheckRead = Pick<operations['changes_detail']['responses'][200]['content']['application/json'],
  'case_revision' | 'change_version_id' | 'can_upload_document_check' | 'document_checks'>;
type Checks = ChangeCheckRead['document_checks'];
type Reload = () => Promise<unknown> | void;

export function DocumentUpload({ label, upload }: { label: string; upload: (file: File) => Promise<void> }) {
  const [uploading, setUploading] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const send = async (file: File) => {
    setUploading(file.name);
    setError(undefined);
    try {
      await upload(file);
    } catch (problem) {
      setError(uploadErrorMessage(problem));
    } finally {
      setUploading(null);
    }
  };

  return <FileUpload label={label} accept={['.pdf', '.docx']} maxBytes={5 * 1024 * 1024}
    pending={uploading !== null} state={uploading ? { status: 'uploading', name: uploading } : undefined}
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
    await reload();
  };

  return (
    <>
      {change.can_upload_document_check && !disabled && (
        <section className="wr-block" aria-label="Upload a change request for Tola">
          <DocumentUpload label="Upload the change request for Tola to compare" upload={upload} />
        </section>
      )}
      <DocumentReview checks={change.document_checks} reload={reload} />
    </>
  );
}

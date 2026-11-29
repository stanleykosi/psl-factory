'use client';

// The replacement panel under one template (inline, not a modal), a draft-style save with proof (F-74). The proof is attached first (a
// PDF the person checked, or one already recorded), then the new file is sent with the template it replaces. The request key is made once
// per opening and reused when the send is repeated. The original version stays until the re-read shows the new one.
import { useId, useState, type KeyboardEvent } from 'react';

import { Button, Callout, FileUpload, formatSize } from '@/components';

import { replaceTemplate, type ReplacedTemplate, type TemplateItem, type TemplatesRead } from './api';
import { OutcomeNotice, type Notice } from './Notice';
import { ProofFields, useProof } from './ProofFields';
import { CHANGED, failureNotice, isUncertain, LOST, useSetupWrite } from './writes';

/** What a template can be uploaded as; the server still checks the file. */
const TEMPLATE_TYPES = ['.docx', '.xlsx', '.pdf'];

type Props = {
  caseId: string;
  row: TemplateItem;
  /** The template read this panel was opened on: its revision and the proofs already recorded. */
  read: Pick<TemplatesRead, 'revision' | 'proofs'>;
  /** The replacement was accepted. The view re-reads and says the outcome from the read. */
  onSent: (result: ReplacedTemplate) => void;
  /** A refusal that means the list is out of date (409): the view re-reads it. */
  onStale: () => void;
  /** Check again after a lost answer: the view re-reads; true when the read worked. */
  onCheck: () => Promise<boolean>;
  onCancel: () => void;
};

export function TemplateUploadPanel({ caseId, row, read, onSent, onStale, onCheck, onCancel }: Props) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | undefined>();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [top, setTop] = useState<string | null>(null);
  const [unsure, setUnsure] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const [proofRevision, setProofRevision] = useState(0);
  const [step, setStep] = useState<'proof' | 'upload'>('upload');
  const { busy, run } = useSetupWrite();
  const proof = useProof(caseId, read.proofs.map((p) => ({ id: p.id, label: `Recorded decision ${p.id} (version ${p.version})` })));

  const send = async () => {
    if (busy || unsure) return;
    setNotice(null);
    setTop(null);
    const proofOk = proof.check();
    const empty = file !== null && file.size === 0;
    setFileError(!file ? 'Choose the new template file.' : empty ? 'That file is empty. Choose another file.' : undefined);
    if (!proofOk || !file || empty) return;
    let held = Math.max(read.revision, proofRevision);
    const result = await run(async () => {
      setStep('proof');
      const evidence = await proof.attach(held, (next) => {
        held = next;
        setProofRevision(next);
      });
      setStep('upload');
      return replaceTemplate(caseId, { previous: row.id, proof: evidence, revision: held, request_key: key, file });
    });
    setStep('upload');
    if (!result) return;
    if (result.ok) {
      onSent(result.value);
      return;
    }
    const { error } = result;
    if (error.kind === 'invalid' || error.kind === 'bad_request') {
      setTop(error.message);
      for (const f of error.fields) {
        if (f.name === 'file') setFileError(f.message);
        else if (f.name === 'proof') proof.mark('choice', f.message);
        else if (f.name === 'decision_reference') proof.mark('reference', f.message);
      }
      return;
    }
    if (error.kind === 'too_large' || error.kind === 'unsupported') {
      setFileError(failureNotice(error).text);
      return;
    }
    if (error.kind === 'stale') {
      setNotice({ tone: 'problem', text: error.message || CHANGED });
      onStale();
      return;
    }
    if (isUncertain(error)) setUnsure(true);
    setNotice(failureNotice(error));
  };

  const checkAgain = async () => {
    if (await onCheck()) {
      setUnsure(false);
      setNotice(null);
    }
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape' && !busy) onCancel();
  };

  return (
    // Escape closes the panel from any control inside it.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <section className="setup-upload" aria-labelledby={`${id}-head`} onKeyDown={onKeyDown}>
      <h2 className="setup-upload__head" id={`${id}-head`}>
        Upload a new version of {row.name}
      </h2>
      {notice && <OutcomeNotice notice={notice} />}
      {unsure && (
        <div>
          <p className="setup-help">{LOST}</p>
          <Button kind="secondary" size="sm" onClick={() => void checkAgain()}>
            Check again
          </Button>
        </div>
      )}
      {top && <Callout kind="problem">{top}</Callout>}
      <FileUpload
        label="New template file"
        prompt="Drop the template here or"
        accept={TEMPLATE_TYPES}
        state={file ? { status: 'uploaded', name: file.name, size: file.size } : { status: 'empty' }}
        pending={busy}
        error={fileError}
        onFile={(chosen) => {
          setFile(chosen);
          setFileError(undefined);
        }}
        onRemove={() => setFile(null)}
      />
      {file && !fileError && <p className="setup-help">{file.name} · {formatSize(file.size)}</p>}
      <ProofFields fields={proof.fields} disabled={busy} />
      <div className="setup-upload__actions">
        <Button busy={busy} busyLabel={step === 'proof' ? 'Attaching proof…' : 'Uploading…'} disabled={unsure} onClick={() => void send()}>
          Upload version
        </Button>
        <Button kind="secondary" disabled={busy} onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </section>
  );
}

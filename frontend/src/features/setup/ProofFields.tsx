'use client';

// The proof a Setup draft stands on (F-74): a signed decision PDF the person uploads and says they checked, or one already recorded for the
// workspace. Recording is two requests (the file, then the decision), shown as one "Attaching proof…" step; neither repeats when the
// save after it has to be sent again.
import { useRef, useState } from 'react';

import { Checkbox, FileUpload, formatSize, Select, TextField } from '@/components';

import { recordProof, uploadProofFile } from './api';

export const REFERENCE_LIMIT = 160;
const NEW_PROOF = 'new';

export type ProofChoice = { id: number; label: string };
export type ProofProblems = Partial<Record<'choice' | 'file' | 'reference' | 'checked', string>>;

/** What the person entered is enough to attach: a chosen proof, or a PDF with its reference and the tick. */
export function proofProblems(entries: { choice: string; file: File | null; reference: string; checked: boolean }): ProofProblems {
  const found: ProofProblems = {};
  if (entries.choice === '') found.choice = 'Choose a proof.';
  if (entries.choice !== NEW_PROOF) return found;
  if (!entries.file) found.file = 'Choose the signed decision PDF.';
  else if (entries.file.size === 0) found.file = 'That file is empty. Choose another file.';
  if (entries.reference.trim() === '') found.reference = 'Enter the decision reference.';
  else if (Array.from(entries.reference.trim()).length > REFERENCE_LIMIT) found.reference = `The reference can be up to ${REFERENCE_LIMIT} characters.`;
  if (!entries.checked) found.checked = 'Tick to confirm you checked it.';
  return found;
}

export function useProof(caseId: string, existing: ProofChoice[]) {
  const [choice, setChoice] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [reference, setReference] = useState('');
  const [checked, setChecked] = useState(false);
  const [problems, setProblems] = useState<ProofProblems>({});
  const uploaded = useRef<{ file: File; id: number } | null>(null);
  const recorded = useRef<{ file: File; reference: string; evidence: number } | null>(null);

  const clear = (...names: (keyof ProofProblems)[]) => setProblems((p) => Object.fromEntries(Object.entries(p).filter(([name]) => !names.includes(name as keyof ProofProblems))));

  /** Checks the entries and marks what is missing; true when a proof can be attached. */
  const check = () => {
    const found = proofProblems({ choice, file, reference, checked });
    setProblems(found);
    return Object.keys(found).length === 0;
  };

  /**
   * The evidence id to save against. A recorded proof is kept: sending the save again does not record a second one. `onRevision` is told
   * the workspace revision the recording returned, which the save must use.
   */
  const attach = async (revision: number, onRevision: (revision: number) => void): Promise<number> => {
    if (choice !== NEW_PROOF) return Number(choice);
    if (!file) throw new Error('No file chosen');
    const text = reference.trim();
    if (recorded.current?.file === file && recorded.current.reference === text) return recorded.current.evidence;
    if (uploaded.current?.file !== file) uploaded.current = { file, id: await uploadProofFile(caseId, file) };
    const done = await recordProof(caseId, { revision, upload_id: uploaded.current.id, decision_reference: text });
    recorded.current = { file, reference: text, evidence: done.id };
    onRevision(done.revision);
    return done.id;
  };

  /** A refused field from the server, by the body's own names. */
  const mark = (name: 'file' | 'reference' | 'choice', message: string) => setProblems((p) => ({ ...p, [name]: message }));

  const fields = {
    choices: existing,
    choice,
    file,
    reference,
    checked,
    problems,
    onChoice: (value: string) => {
      setChoice(value);
      clear('choice');
    },
    onFile: (chosen: File | null) => {
      setFile(chosen);
      clear('file');
    },
    onReference: (value: string) => {
      setReference(value);
      clear('reference');
    },
    onChecked: (value: boolean) => {
      setChecked(value);
      clear('checked');
    },
  };
  return { fields, check, attach, mark };
}

type Fields = ReturnType<typeof useProof>['fields'];

export function ProofFields({ fields, disabled = false }: { fields: Fields; disabled?: boolean }) {
  const { choices, choice, file, problems } = fields;
  return (
    <>
      <Select
        label="Proof"
        placeholder="Choose a proof"
        options={[...choices.map((c) => ({ value: String(c.id), label: c.label })), { value: NEW_PROOF, label: 'Upload a new signed decision' }]}
        value={choice === '' ? undefined : choice}
        disabled={disabled}
        error={problems.choice}
        onChange={fields.onChoice}
      />
      {choice === NEW_PROOF && (
        <>
          <FileUpload
            label="Signed decision (PDF)"
            prompt="Drop the signed decision here or"
            accept={['.pdf']}
            state={file ? { status: 'uploaded', name: file.name, size: file.size } : { status: 'empty' }}
            pending={disabled}
            error={problems.file}
            onFile={(chosen) => fields.onFile(chosen)}
            onRemove={() => fields.onFile(null)}
          />
          {file && !problems.file && <p className="setup-help">{file.name} · {formatSize(file.size)}</p>}
          <TextField label="Decision reference" value={fields.reference} disabled={disabled} error={problems.reference} hint={`${Array.from(fields.reference).length} / ${REFERENCE_LIMIT}`} onChange={(e) => fields.onReference(e.target.value)} />
          <Checkbox label="I checked this is the signed decision." checked={fields.checked} disabled={disabled} error={problems.checked} onChange={(e) => fields.onChecked(e.target.checked)} />
        </>
      )}
    </>
  );
}

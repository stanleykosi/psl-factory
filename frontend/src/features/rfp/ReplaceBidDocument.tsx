'use client';

// 6 Dec 2026: "Replace the bid document" on the Costing work page, for the PMO Lead who assigns the bid and for its PM
// (the server's `bid_document` read says who). A small drawer: the right file, the reason, and the deadline (kept unless
// changed). The old file stays in the bid's history; the PM, the costing work and the deadline carry over. Nothing
// here decides who may replace or until when: the server's read and its answer do.
import { useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, DateField, Drawer, FileUpload, formatDateTime, TextArea, useIsPhone, useToast, ValidationSummary, type FileState } from '@/components';

import { DOCUMENT_MAX_BYTES, DOCUMENT_TYPES, REASON_MAX, replaceBidDocument, type BidDocument } from './receivedBids';

export const REPLACE_TEXT = {
  button: 'Replace the bid document',
  title: 'Replace the bid document',
  intro: 'Use this when the bid was logged with the wrong file. The old file stays in the bid’s history. The PM, the costing work and the deadline carry over.',
  file: 'The correct bid document',
  fileHint: 'Word or PDF, up to 5 MB',
  reason: 'Why is it being replaced?',
  deadline: 'Deadline',
  deadlineHint: 'Kept as it is unless you change it',
  submit: 'Replace the document',
  cancel: 'Cancel',
  done: 'Bid document replaced.',
  history: 'Bid document history',
  unknown: 'We couldn’t confirm the document was replaced. Check the bid before trying again.',
} as const;

/** An ISO date-time as the date field's local value ("2026-12-09T14:00"), or '' for none. */
export function localValue(iso: string | null): string {
  if (!iso) return '';
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}T${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

const refuse = (file: Pick<File, 'name' | 'size'>) =>
  !DOCUMENT_TYPES.some((type) => file.name.toLowerCase().endsWith(type)) ? 'Choose a Word or PDF file.' : file.size > DOCUMENT_MAX_BYTES ? 'Choose a file of 5 MB or less.' : null;

function Form({ doc, onClose, onDone }: { doc: BidDocument; onClose: () => void; onDone: (reason: string) => void }) {
  const phone = useIsPhone();
  const [file, setFile] = useState<File | null>(null);
  const [state, setState] = useState<FileState>({ status: 'empty' });
  const [reason, setReason] = useState('');
  const [deadline, setDeadline] = useState(localValue(doc.deadline_at));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const submit = async () => {
    const found: Record<string, string> = {};
    if (!file) found.document = 'Choose the correct file to continue.';
    else if (refuse(file)) found.document = refuse(file) ?? '';
    if (!reason.trim()) found.reason = 'Give a reason to continue.';
    else if (reason.length > REASON_MAX) found.reason = `Use ${REASON_MAX} characters or fewer.`;
    if (deadline && Number.isNaN(new Date(deadline).getTime())) found.deadline_at = 'Choose the deadline date and time.';
    setErrors(found);
    if (Object.keys(found).length > 0 || !file) return void setAttempt((n) => n + 1);
    setBusy(true);
    setNotice(null);
    // only a changed deadline is sent; otherwise the server keeps the current one
    const changed = deadline !== localValue(doc.deadline_at) && deadline !== '';
    try {
      await replaceBidDocument(doc.case_id, { intake: doc.intake_id, reason: reason.trim(), deadlineAt: changed ? new Date(deadline).toISOString() : undefined, document: file });
      onDone(reason.trim());
    } catch (error) {
      if (error instanceof ApiError && error.fields?.length) setErrors(Object.fromEntries(error.fields.map((f) => [f.name === 'document' ? 'document' : f.name, f.message])));
      else setNotice(error instanceof ApiError && error.status >= 400 && error.status < 500 ? error.message : REPLACE_TEXT.unknown);
      setAttempt((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };

  const problems = Object.entries(errors).map(([name, message]) => ({ fieldId: `rd-${name}`, message }));
  return (
    <Drawer
      className="rfp-assign"
      keepTop
      title={REPLACE_TEXT.title}
      onClose={onClose}
      footer={
        <>
          {!phone && (
            <Button kind="secondary" onClick={onClose}>
              {REPLACE_TEXT.cancel}
            </Button>
          )}
          <Button type="submit" form="replace-bid-form" kind="start" size={phone ? 'lg' : 'md'} block={phone} busy={busy} busyLabel="Saving…">
            {REPLACE_TEXT.submit}
          </Button>
        </>
      }
    >
      <form
        id="replace-bid-form"
        className="rfp-assign__body"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <ValidationSummary attempt={attempt} problems={problems} />
        <Callout kind="info">{REPLACE_TEXT.intro}</Callout>
        {notice && <Callout kind="problem">{notice}</Callout>}
        <div className="resp-field" id="rd-document" tabIndex={-1}>
          <FileUpload
            label={REPLACE_TEXT.file}
            state={state}
            accept={[]}
            maxBytes={null}
            hint={REPLACE_TEXT.fileHint}
            error={errors.document}
            disabledReason={busy ? 'Saving…' : undefined}
            onFile={(chosen) => {
              const refused = refuse(chosen);
              setFile(chosen);
              setErrors((e) => ({ ...e, document: refused ?? '' }));
              setState(refused ? { status: 'error', name: chosen.name, message: refused } : { status: 'uploaded', name: chosen.name, size: chosen.size });
            }}
            onRemove={() => {
              setFile(null);
              setState({ status: 'empty' });
            }}
          />
        </div>
        <div className="resp-field" id="rd-reason">
          <TextArea id="rd-reason-field" label={REPLACE_TEXT.reason} limit={REASON_MAX} value={reason} readOnly={busy} error={errors.reason} onChange={(event) => setReason(event.target.value)} />
        </div>
        <div className="resp-field" id="rd-deadline_at">
          <DateField time id="rd-deadline-field" label={REPLACE_TEXT.deadline} hint={REPLACE_TEXT.deadlineHint} value={deadline} disabled={busy} error={errors.deadline_at} onChange={setDeadline} />
        </div>
      </form>
    </Drawer>
  );
}

/** The bid document line of the Costing work page: its replacements and, for who may, the button. */
export function ReplaceBidDocument({ doc, reload }: { doc: BidDocument; reload: () => unknown }) {
  const [open, setOpen] = useState(false);
  const [added, setAdded] = useState<{ reason: string; at: string }[]>([]);
  const toast = useToast();
  const rows = [...doc.replacements.map((r) => ({ key: `${r.intake_id}`, text: `Replaced on ${formatDateTime(r.replaced_at)} by ${r.by}: ${r.reason}` })), ...added.map((r) => ({ key: r.at, text: `Replaced on ${formatDateTime(r.at)} by you: ${r.reason}` }))];
  return (
    <section className="psl-panel" aria-labelledby="bid-document-head">
      <h2 id="bid-document-head" className="psl-panel__head">
        Bid document
      </h2>
      <div className="psl-panel__body ws-section__body">
        {rows.length > 0 && (
          <ul className="ws-rows" aria-label={REPLACE_TEXT.history}>
            {rows.map((row) => (
              <li key={row.key} className="ws-row">
                {row.text}
              </li>
            ))}
          </ul>
        )}
        {doc.allowed ? (
          <Button kind="secondary" size="sm" onClick={() => setOpen(true)}>
            {REPLACE_TEXT.button}
          </Button>
        ) : (
          doc.reason && <p className="psl-hint">{doc.reason}</p>
        )}
      </div>
      {open && (
        <Form
          doc={doc}
          onClose={() => setOpen(false)}
          onDone={(reason) => {
            setAdded((all) => [...all, { reason, at: new Date().toISOString() }]);
            setOpen(false);
            toast.show(REPLACE_TEXT.done);
            void reload();
          }}
        />
      )}
    </section>
  );
}

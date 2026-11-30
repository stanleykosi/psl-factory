'use client';

// SCR-09: upload one provider's file, and the file error board for a file that was refused or held. The file is checked here first
// (size, then the provider's listed formats) and a refused file is never sent. Optional fields are sent only when filled; the
// completeness has no default. "Nothing was imported" is said only when the response confirms the input is held or refused.
import { useState } from 'react';

import type { PayrollInput, PayrollInputs, PayrollProviderOption } from '@/api/types';
import { Button, Callout, Checkbox, DateField, FileUpload, PROOF_MAX_BYTES, RadioGroup, Select, TextField, type FileState } from '@/components';

import { expectedSheet, refuseUpload, TEXT, uploadBody, type UploadForm as Form, emptyUpload } from './model';
import type { Notice, Outcome } from './hooks';

export type Board = { provider: string; messages: string[]; held: boolean; codes: string[] };

/** The board for a 201 that did not import, or null when the file was accepted. */
export const boardOf = (input: PayrollInput): Board | null => (!input.accepted || input.status === 'held' ? { provider: input.provider, messages: input.findings.map((f) => f.message), held: true, codes: input.codes.filter((c) => !input.findings.some((f) => f.code === c)) } : null);

export function UploadForm({ data, notice, busy, locked, onSend, onTemplate, board, onBoard }: {
  data: PayrollInputs;
  notice: Notice | null;
  busy: boolean;
  locked: boolean;
  onSend: (make: (key: string) => FormData) => Promise<{ outcome: Outcome; input?: PayrollInput }>;
  onTemplate: (provider: string, format: 'json' | 'csv' | 'xlsx') => void;
  board: Board | null;
  onBoard: (b: Board | null) => void;
}) {
  const [form, setForm] = useState<Form>(() => emptyUpload(data.request.providers[0] ?? ''));
  const [refused, setRefused] = useState<string | null>(null);
  const [replaces, setReplaces] = useState(false);
  const [dismissed, setDismissed] = useState<Notice | null>(null);
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const option = data.provider_options.find((o) => o.provider === form.provider);
  const earlier = data.inputs.filter((i) => i.provider === form.provider);
  const mine = notice?.scope === 'upload' ? notice : null;
  const field = (name: string) => mine?.fields[name];
  const held = locked ? TEXT.uncertain : form.provider === '' ? 'Choose the provider first.' : form.file === null ? 'Choose a file first.' : replaces && form.replacesId === '' ? 'Choose the file this replaces.' : null;
  const state: FileState = refused && form.file ? { status: 'error', name: form.file.name, message: refused } : form.file ? { status: 'uploaded', name: form.file.name, size: form.file.size } : { status: 'empty' };

  async function press() {
    if (held !== null || busy || !form.file) return;
    const why = refuseUpload(form.file, option);
    if (why) {
      setRefused(why);
      return;
    }
    const sent = { ...form, replacesId: replaces ? form.replacesId : '' };
    const { outcome, input } = await onSend((key) => uploadBody(sent, data.revision, key) as FormData);
    if (outcome === 'sent') {
      const next = input ? boardOf(input) : null;
      onBoard(next);
      if (!next) setForm(emptyUpload(form.provider));
      setReplaces(false);
    }
  }

  // a 422 is a board too: the person's own fields, in the server's words for them
  const fromFields: Board | null = mine?.kind === 'error' && mine !== dismissed && Object.keys(mine.fields).length > 0 ? { provider: form.provider, messages: Object.values(mine.fields), held: true, codes: [] } : null;
  const shown = board ?? fromFields;
  const sheet = expectedSheet(data.provider_options.find((o) => o.provider === shown?.provider));

  return (
    <div className="pr-stack">
      {shown && (
        <FileErrorBoard
          board={shown}
          sheet={sheet}
          option={data.provider_options.find((o) => o.provider === shown.provider)}
          onTemplate={onTemplate}
          onAgain={() => {
            onBoard(null);
            setDismissed(mine);
          }}
        />
      )}
      <form
        className="pr-form"
        aria-label="Upload a provider file"
        onSubmit={(ev) => {
          ev.preventDefault();
          void press();
        }}
      >
        <RadioGroup legend="Which provider’s file" options={data.request.providers.map((p) => ({ value: p, label: p }))} value={form.provider || undefined} onChange={(v) => set({ provider: v, file: null, replacesId: '' })} />
        <FileUpload
          label="Provider file"
          state={state}
          pending={busy}
          accept={(option?.formats ?? []).map((f) => `.${f}`)}
          maxBytes={PROOF_MAX_BYTES}
          onFile={(file) => {
            setRefused(null);
            set({ file });
          }}
          onRemove={() => {
            setRefused(null);
            set({ file: null });
          }}
          error={field('file')}
        />
        <TextField label="Source version" optional value={form.sourceVersion} onChange={(ev) => set({ sourceVersion: ev.target.value })} error={field('source_version')} />
        <DateField label="Extracted at" optional time value={form.extractedAt} onChange={(v) => set({ extractedAt: v })} error={field('extracted_at')} />
        <RadioGroup
          legend="Is the export complete?"
          options={[
            { value: 'complete', label: 'Complete' },
            { value: 'partial', label: 'Partial' },
            { value: 'unknown', label: 'Unknown' },
          ]}
          value={form.completeness || undefined}
          onChange={(v) => set({ completeness: v as Form['completeness'] })}
          error={field('completeness')}
        />
        <TextField label="Control total" optional hint="Left empty, it is recorded as not given." value={form.controlTotal} onChange={(ev) => set({ controlTotal: ev.target.value })} error={field('control_total')} />
        {earlier.length > 0 && <Checkbox label="This replaces an earlier file" checked={replaces} onChange={(ev) => setReplaces(ev.target.checked)} />}
        {replaces && <Select label="Which file" placeholder="Choose the file" options={earlier.map((i) => ({ value: String(i.id), label: `Version ${i.version}` }))} value={form.replacesId || undefined} onChange={(v) => set({ replacesId: v })} error={field('replaces_input_id')} />}
        {mine?.kind === 'error' && !fromFields && <Callout kind="problem">{mine.text}</Callout>}
        <div className="pr-buttons">
          <Button type="submit" busy={busy} busyLabel="Uploading…" disabled={busy || held !== null} reason={held}>
            Upload file
          </Button>
        </div>
      </form>
    </div>
  );
}

/** The two or three things the person can do about a file that was not imported. */
function FileErrorBoard({ board, sheet, option, onTemplate, onAgain }: { board: Board; sheet: string | null; option: PayrollProviderOption | undefined; onTemplate: (p: string, f: 'json' | 'csv' | 'xlsx') => void; onAgain: () => void }) {
  return (
    <section className="pr-card" aria-label="This file wasn’t imported">
      <h3 className="pr-title">This file wasn’t imported</h3>
      {board.messages.map((m, i) => (
        <p key={i} className="pr-line">
          {m}
        </p>
      ))}
      {board.codes.map((c) => (
        <p key={c} className="pr-code">
          {c}
        </p>
      ))}
      {sheet && <p className="pr-line">What we expected: a sheet called {sheet}.</p>}
      {board.held && <p className="pr-line">{TEXT.nothingChanged}</p>}
      <div className="pr-buttons">
        <Button kind="secondary" onClick={onAgain}>
          Upload again
        </Button>
        <TemplateButtons provider={board.provider} option={option} onTemplate={onTemplate} />
      </div>
    </section>
  );
}

/** "Download template": one button per format the provider lists, and only those. */
export function TemplateButtons({ provider, option, onTemplate }: { provider: string; option: PayrollProviderOption | undefined; onTemplate: (p: string, f: 'json' | 'csv' | 'xlsx') => void }) {
  const formats = option?.formats ?? [];
  return (
    <>
      {formats.map((f) => (
        <Button key={f} kind="secondary" onClick={() => onTemplate(provider, f)}>
          {formats.length > 1 ? `Download template (${f})` : 'Download template'}
        </Button>
      ))}
    </>
  );
}

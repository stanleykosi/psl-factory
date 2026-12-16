'use client';

// F-105: the accounting panel's own controls (the adapter's `Actions` slot): where to go from a held board, the mapping rows, the
// corrected-extract form of a returned run, and recheck reviewers and reassess where the read offers them. A control the read does
// not offer is absent; the page has no rule about who may act. Sending, locking and error words are useWorkCommand's. The result of
// a press is told from the re-read, and a 403 never shows the server's reason.
import Link from 'next/link';
import { useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { Button, Callout, useToastWhen, DateField, FileUpload, RadioGroup, Select, TextArea, TextField } from '@/components';
import { newIdempotencyKey } from '@/features/start-work/intake';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand, WORK_COMMAND_TEXT, type CommandNotice } from '@/features/workspace/useWorkCommand';

import type { Readback } from './accountingAdapter';
import { ReviewPanels } from './ReviewPanels';
import { PUBLISH_TEXT, NOTE_MAX } from './publishModel';
import { amountWord, correctedHeld, correctedInputs, emptyCorrected, extractLabel, IDS, ledgerWord, nextAfterRow, TEXT, unitWord, type CorrectedForm, type MappingRead, type MappingRow } from './model';
import './accounts.css';

type Send = ReturnType<typeof useWorkCommand>;

/** The notice's words: a changed record says to check and try again, and a refusal never carries the server's reason. */
export function noticeText(notice: CommandNotice): string {
  if (notice.text === WORK_COMMAND_TEXT.changed) return TEXT.changedTry;
  if (notice.text === 'You can’t do this.') return notice.text;
  return notice.detail ? `${notice.text} ${notice.detail}` : notice.text;
}

function MappingBlock({ mapping, caseId }: { mapping: MappingRead; caseId: string }) {
  const [rows, setRows] = useState<MappingRow[]>(mapping.rows);
  const [more, setMore] = useState(mapping.has_more_rows);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const after = nextAfterRow(rows);

  async function showMore() {
    if (after === null || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      const page = await call(liveApi.GET('/api/v1/projects/{case_id}/accounting-mappings/{mapping_id}', { params: { path: { case_id: caseId, mapping_id: mapping.id }, query: { after_row: after } } }));
      setRows((now) => [...now, ...page.rows]);
      setMore(page.has_more_rows);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ai-block" aria-label="Mapped rows">
      <h3 className="ai-sub">Mapped rows</h3>
      <p className="ai-line">
        {mapping.entity} · {mapping.period} · {mapping.currency} · Unit: {unitWord(mapping.unit)}
      </p>
      <p className="ai-line">{ledgerWord(mapping.ledger_posted)}</p>
      {rows.length === 0 ? (
        <p className="ai-line">No rows yet.</p>
      ) : (
        <ul className="ai-rows" aria-label="Mapped rows">
          {rows.map((r, i) => (
            <li key={`${i}-${r.account}`} className="ai-row">
              <span className="ai-account">{r.account}</span>
              <dl className="ai-scope">
                <div>
                  <dt>Report line</dt>
                  <dd>{r.report_line ?? 'Unknown'}</dd>
                </div>
                <div>
                  <dt>Amount</dt>
                  <dd className="ai-num">{amountWord(r.amount)}</dd>
                </div>
                <div>
                  <dt>Source line</dt>
                  <dd>{r.source_line === null ? 'Unknown' : String(r.source_line)}</dd>
                </div>
              </dl>
            </li>
          ))}
        </ul>
      )}
      {more && after !== null && (
        <div className="ai-buttons">
          <Button kind="secondary" busy={busy} busyLabel="Loading…" onClick={() => void showMore()}>
            Show more rows
          </Button>
        </div>
      )}
      {more && after === null && <p className="ai-note">{TEXT.noPaging}</p>}
      {failed && <Callout kind="warning">We couldn’t load more rows. Try again.</Callout>}
    </section>
  );
}

function CorrectedForm({ readback, send, command }: { readback: Readback; send: Send; command: CommandDescriptor }) {
  const [form, setForm] = useState<CorrectedForm>(emptyCorrected);
  const key = useRef<string>(newIdempotencyKey());
  const set = (patch: Partial<CorrectedForm>) => setForm((f) => ({ ...f, ...patch }));
  const held = correctedHeld(form);
  const locked = send.lockedReason(command.id);
  const reason = command.disabledReason ?? locked ?? held;
  const options = readback.extracts.map((e) => ({ value: String(e.id), label: extractLabel(e) }));

  async function press() {
    if (reason !== null || send.busy) return;
    const outcome = await send.run(command, correctedInputs(form, key.current));
    // a definitive answer makes the next press a new attempt; a lost one keeps the key
    if (outcome === 'sent' || outcome === 'refused') key.current = newIdempotencyKey();
    if (outcome === 'sent') setForm(emptyCorrected());
  }

  return (
    <form
      className="ai-form"
      aria-label="Upload a corrected extract"
      onSubmit={(ev) => {
        ev.preventDefault();
        void press();
      }}
    >
      <h3 className="ai-sub">Upload a corrected extract</h3>
      <FileUpload label="Corrected file" accept={[]} maxBytes={null} state={form.file ? { status: 'uploaded', name: form.file.name, size: form.file.size } : { status: 'empty' }} onFile={(file) => set({ file })} onRemove={() => set({ file: null })} />
      <TextField label="Reference" maxLength={160} value={form.reference} onChange={(ev) => set({ reference: ev.target.value })} />
      <DateField label="Extracted at" time value={form.extractedAt} onChange={(v) => set({ extractedAt: v })} />
      <RadioGroup
        legend="Is the extract complete?"
        options={[
          { value: 'complete', label: 'Complete' },
          { value: 'partial', label: 'Partial' },
          { value: 'unknown', label: 'Unknown' },
        ]}
        value={form.completeness || undefined}
        onChange={(v) => set({ completeness: v as CorrectedForm['completeness'] })}
      />
      <TextField label="Control total" optional hint="Not given if left empty." value={form.controlTotal} onChange={(ev) => set({ controlTotal: ev.target.value })} />
      {options.length === 0 ? (
        <p className="ai-note">{TEXT.noEvidence}</p>
      ) : (
        <Select label="Source evidence" placeholder="Choose the source evidence" options={options} value={form.sourceEvidenceId || undefined} onChange={(v) => set({ sourceEvidenceId: v })} />
      )}
      <div className="ai-buttons">
        <Button type="submit" busy={send.pending === command.id} busyLabel="Sending…" disabled={send.busy || reason !== null || options.length === 0} reason={options.length === 0 ? TEXT.noEvidence : reason}>
          {command.label}
        </Button>
      </div>
    </form>
  );
}

function ReassessForm({ send, command }: { send: Send; command: CommandDescriptor }) {
  const [reason, setReason] = useState('');
  const held = reason.trim() === '' ? 'Write the reason.' : reason.length > NOTE_MAX ? PUBLISH_TEXT.reasonLong : null;
  const why = command.disabledReason ?? send.lockedReason(command.id) ?? held;
  async function press() {
    if (why !== null || send.busy) return;
    if ((await send.run(command, { reason: reason.trim() })) === 'sent') setReason('');
  }
  return (
    <form
      className="ai-form"
      aria-label="Reassess"
      onSubmit={(ev) => {
        ev.preventDefault();
        void press();
      }}
    >
      <TextArea label="Why reassess" value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <div className="ai-buttons">
        <Button type="submit" kind="secondary" busy={send.pending === command.id} busyLabel="Sending…" disabled={send.busy || why !== null} reason={why}>
          {command.label}
        </Button>
      </div>
    </form>
  );
}

/** `bare`: the station page (finance/accounts-stations) draws the mapping and the reviews itself; the links, corrected extract, recheck and reassess stay. */
export function AccountingActions({ readback, ctx, commands, reload, onAccessLost, bare = false }: LineActionsProps<Readback> & { bare?: boolean }) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  // what a press did is a toast, said only from the re-read (D-151)
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const w = readback.work;
  // the note of the last decision pressed, shown back when the record changed and the task is gone
  const [lastNote, setLastNote] = useState('');
  const recheck = commands.find((c) => c.id === IDS.recheck);
  const reassess = commands.find((c) => c.id === IDS.reassess);
  const upload = commands.find((c) => c.id === IDS.upload);
  const returned = w.correction !== null && upload !== undefined;
  const links: { href: string; label: string }[] = [];
  if (ctx.state === 'owner_needed') links.push({ href: '/setup/delegation', label: 'Open delegation' });
  if (ctx.state === 'setup_needed') links.push({ href: '/setup/rules/finance', label: 'Open Finance rules' });
  if (w.predecessor_id !== null) links.push({ href: `/work/${w.predecessor_id}`, label: 'Replaces an earlier version' });
  if (w.successor_id !== null) links.push({ href: `/work/${w.successor_id}`, label: 'Replaced by a newer version' });
  links.push({ href: `/projects/${readback.caseId}/accounts`, label: 'Trial balances for this project' });

  return (
    <div className="ai-block">
      <ul className="ai-links">
        {links.map((l) => (
          <li key={l.href + l.label}>
            <Link className="psl-link" href={l.href}>
              {l.label}
            </Link>
          </li>
        ))}
      </ul>
      {!bare && readback.mapping && <MappingBlock key={`${ctx.revision}-${readback.mapping.id}`} mapping={readback.mapping} caseId={readback.caseId} />}
      {!bare && readback.mappingFailed && <Callout kind="warning">We couldn’t load the mapped rows.</Callout>}
      {!bare && <ReviewPanels work={w} commands={commands} send={send} onNote={setLastNote} />}
      {lastNote.trim() !== '' && send.notice?.kind === 'error' && send.notice.text === WORK_COMMAND_TEXT.changed && !w.tasks.some((t) => t.can_decide) && <TextArea label="Your unsent note" readOnly value={lastNote} onChange={() => undefined} />}
      {returned && <CorrectedForm readback={readback} send={send} command={upload} />}
      {(recheck || reassess) && (
        <section className="ai-block" aria-label="Reviewers">
          {recheck && (
            <div className="ai-buttons">
              <Button kind="secondary" busy={send.pending === recheck.id} busyLabel="Sending…" disabled={send.busy || (recheck.disabledReason ?? send.lockedReason(recheck.id)) !== null} reason={recheck.disabledReason ?? send.lockedReason(recheck.id)} onClick={() => void send.run(recheck)}>
                {recheck.label}
              </Button>
            </div>
          )}
          {reassess && <ReassessForm send={send} command={reassess} />}
        </section>
      )}
      {send.notice?.kind === 'error' && <Callout kind="problem">{noticeText(send.notice)}</Callout>}
    </div>
  );
}

'use client';

// F-101B: the income schedule's three writes, drawn under F-101's decision form (the adapter's `Actions` slot): correct and resubmit
// a returned row, settle the rows still marked "not assessed" for duplicates, and export as an adjustment. A form is drawn only when
// the read offers its command (the adapter describes them from `returned`, a `not_assessed` row and `can_export`); who may press is
// the server's answer. Evidence is always chosen from the read's `evidence[]`, never typed. The page adds, counts and compares no
// amounts: a total is the one the read serves, an unknown amount reads Unknown. Sending, locking and error words are
// useWorkCommand's; the result is told from the re-read, never from the 201. Not drawn (no field supplies them): "posted to the
// ledger", who approves an adjustment, a note on an export.
import Link from 'next/link';
import { useState } from 'react';

import type { LiveSchedule } from '@/api/types';
import { Button, Callout, Segmented, Select, TextArea, useIsPhone, useToastWhen, type SelectOption } from '@/components';

import type { CommandDescriptor, LineActionsProps } from './adapter';
import { amountText, codeText, UNKNOWN } from './incomeSchedulesAdapter';
import { IncomeScheduleReview } from './IncomeScheduleReview';
import { useWorkCommand, WORK_COMMAND_TEXT, type WorkCommandOutcome } from './useWorkCommand';

const REASON_LIMIT = 2000;
const RELATIONSHIPS = [
  { value: 'disaggregation', label: 'Disaggregation' },
  { value: 'reclassification', label: 'Reclassification' },
  { value: 'additive', label: 'Additive' },
] as const;
const TREATMENTS = [
  { value: 'already_represented', label: 'Merge it: already in the accounts' },
  { value: 'separately_justified', label: 'Keep it: a separate item' },
] as const;
const KINDS = [
  { value: 'additive', label: 'Additive' },
  { value: 'reclassification', label: 'Reclassification' },
] as const;
type Relationship = (typeof RELATIONSHIPS)[number]['value'];
type Treatment = (typeof TREATMENTS)[number]['value'];
type Kind = (typeof KINDS)[number]['value'];
const settled: Record<string, string> = { already_represented: 'Already in the accounts', separately_justified: 'Separately justified' };

const NEED_CHOICE = 'Choose how this row should be treated.';
const NEED_TREATMENTS = 'Choose a treatment for every row.';
const NEED_EVIDENCE = 'Choose the evidence this rests on.';
const NEED_REASON = 'Add a reason.';
const NEED_KIND = 'Choose the kind of adjustment.';
const NO_EVIDENCE_SETTLE = 'There is no evidence on this schedule to cite, so duplicates can’t be settled yet.';
const NO_EVIDENCE_EXPORT = 'There is no evidence on this schedule to cite, so it can’t be exported yet.';
// this line's words for what the shared sender says
const WORDS: Record<string, string> = {
  [WORK_COMMAND_TEXT.changed]: 'This schedule changed while you were reading it, so nothing was recorded.',
  [WORK_COMMAND_TEXT.uncertain]: 'We couldn’t confirm that this was recorded. Check the schedule before trying again.',
};
const SENT: Record<string, string> = { resubmit: 'Your correction is sent.', settle: 'Your settlement is sent.', export: 'The export is sent.' };

/** Which form the last press came from, so its notice is drawn beside it. */
type Where = 'settle' | 'export' | `resubmit:${string}`;

const REFERENCE = /^[0-9a-f]{32}$/;
/** What a row is called on the page: the caller's words for it, else its place in the schedule. A reference is never shown or read aloud. */
type NameOf = (key: string) => string;

export function IncomeSchedulesActions(props: LineActionsProps<LiveSchedule> & { names?: Record<string, string>; /** The review's decision is drawn elsewhere. */ reviewForm?: boolean }) {
  const { readback, ctx, commands, reload, onAccessLost, names, reviewForm = true } = props;
  const nameOf: NameOf = (key) => {
    const at = readback.income?.rows.findIndex((r) => r.key === key) ?? -1;
    return names?.[key] ?? (REFERENCE.test(key) ? `Income line${at < 0 ? '' : ` ${at + 1}`}` : key);
  };
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const phone = useIsPhone();
  const [where, setWhere] = useState<Where | null>(null);

  const resubmit = commands.find((c) => c.id === 'income-schedules.resubmit');
  const settle = commands.find((c) => c.id === 'income-schedules.resolve-duplicates');
  const exportCommand = commands.find((c) => c.id === 'income-schedules.export');

  const notice = send.notice;
  const done = notice?.kind === 'success' && where ? SENT[where.split(':')[0] === 'resubmit' ? 'resubmit' : where] : null;
  useToastWhen(done);

  const noticeFor = (form: Where) =>
    where === form && notice?.kind === 'error' ? (
      <Callout kind="problem">
        {WORDS[notice.text] ?? notice.text}
        {notice.detail && <> {notice.detail}</>}
      </Callout>
    ) : null;
  const press = async (form: Where, command: CommandDescriptor, inputs: Record<string, unknown>): Promise<WorkCommandOutcome> => {
    setWhere(form);
    return send.run(command, inputs);
  };
  const exports = readback.exports;

  return (
    <>
      {reviewForm && <IncomeScheduleReview {...props} />}
      {resubmit && readback.returned && readback.schedule_id !== null && (
        <section className="wr-block isa-block" aria-label="Correct and resubmit">
          <h3 className="wr-head">Correct and resubmit</h3>
          {readback.returned.rows.map((row) => (
            <ResubmitForm
              key={row.key}
              rowKey={row.key}
              name={nameOf(row.key)}
              current={row.relationship}
              command={resubmit}
              send={send}
              phone={phone}
              busy={where === `resubmit:${row.key}`}
              onPress={(relationship) => press(`resubmit:${row.key}`, resubmit, { schedule_id: readback.schedule_id, return_id: readback.returned?.review_id, row_key: row.key, relationship })}
              notice={noticeFor(`resubmit:${row.key}`)}
            />
          ))}
        </section>
      )}
      {settle && readback.income && (
        <SettleForm
          readback={readback}
          nameOf={nameOf}
          named={names !== undefined}
          command={settle}
          send={send}
          phone={phone}
          busy={where === 'settle'}
          onPress={(inputs) => press('settle', settle, inputs)}
          notice={noticeFor('settle')}
        />
      )}
      {exportCommand && (
        <ExportForm
          readback={readback}
          nameOf={nameOf}
          named={names !== undefined}
          command={exportCommand}
          send={send}
          phone={phone}
          busy={where === 'export'}
          onPress={(inputs) => press('export', exportCommand, inputs)}
          notice={noticeFor('export')}
        />
      )}
      {exports.length > 0 && (
        <section className="wr-block isa-block" aria-label="Exports">
          <h3 className="wr-head">Exports</h3>
          <ul className="isa-list">
            {exports.map((e) => (
              <li key={e.id} className="isa-export">
                <span>{codeText(e.kind)}</span>
                <Link href={`/projects/${ctx.caseId}/accounting-adjustments/${e.adjustment_id}?work=${ctx.workId}`}>View adjustment {e.adjustment_id}</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

type Send = ReturnType<typeof useWorkCommand>;
type FormProps<I> = {
  command: CommandDescriptor;
  send: Send;
  phone: boolean;
  busy: boolean;
  onPress: (inputs: I) => Promise<WorkCommandOutcome>;
  notice: React.ReactNode;
};

const evidenceOptions = (rows: LiveSchedule['evidence']): SelectOption[] => rows.map((e) => ({ value: String(e.id), label: e.label }));
/** Why the button is off, or null: the descriptor's own reason (a missing version), then the uncertain lock. */
const lockReason = (command: CommandDescriptor, send: Send) => command.disabledReason ?? send.lockedReason(command.id);

function ResubmitForm({ rowKey, name, current, command, send, phone, busy, onPress, notice }: FormProps<Relationship> & { rowKey: string; name: string; current: string }) {
  const [choice, setChoice] = useState<Relationship | undefined>(undefined);
  const locked = lockReason(command, send);
  const gate = locked ?? (choice ? null : NEED_CHOICE);
  const labelId = `isa-resubmit-${rowKey}`;
  return (
    <div className="isa-form">
      <h4 className="wr-sub" id={labelId}>
        {name}
      </h4>
      <p className="wr-line">Currently: {RELATIONSHIPS.find((r) => r.value === current)?.label ?? codeText(current)}</p>
      <Segmented labelledBy={labelId} options={[...RELATIONSHIPS]} value={choice} onChange={setChoice} phone={phone} />
      <div className="wr-buttons">
        <Button
          kind="primary"
          disabled={send.busy || gate !== null}
          busy={busy && send.pending === command.id && !send.lockedReason(command.id)}
          busyLabel="Working…"
          reason={gate}
          onClick={() => {
            if (choice && gate === null) void onPress(choice).then((outcome) => outcome === 'sent' && setChoice(undefined));
          }}
        >
          Correct and resubmit
        </Button>
      </div>
      {notice}
    </div>
  );
}

type RowsProps = FormProps<Record<string, unknown>> & { readback: LiveSchedule; nameOf: NameOf; /** The names already carry each amount. */ named: boolean };

function SettleForm({ readback, nameOf, named, command, send, phone, busy, onPress, notice }: RowsProps) {
  const [choices, setChoices] = useState<Record<string, Treatment>>({});
  const [evidenceId, setEvidenceId] = useState('');
  const [reason, setReason] = useState('');
  const rows = readback.income?.rows ?? [];
  const open = rows.filter((r) => r.duplicate_state === 'not_assessed');
  const done = rows.filter((r) => r.duplicate_state !== 'not_assessed');
  // a choice for a row the re-read no longer lists is dropped, and the page says so
  const gone = Object.keys(choices).filter((k) => !open.some((r) => r.key === k));
  // a duplicate check rests on a Finance review only
  const proof = readback.evidence.filter((e) => e.kind === 'finance_review');
  const chosen = proof.find((e) => String(e.id) === evidenceId);
  const text = reason.trim();
  const locked = lockReason(command, send);
  const gate =
    locked ??
    (open.some((r) => !choices[r.key]) ? NEED_TREATMENTS : !chosen ? NEED_EVIDENCE : text === '' ? NEED_REASON : text.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null);
  const noEvidence = proof.length === 0;

  const submit = async () => {
    if (!chosen || gate !== null) return;
    const outcome = await onPress({ schedule_id: readback.schedule_id, decisions: open.map((r) => ({ key: r.key, treatment: choices[r.key] })), evidence_id: chosen.id, reason: text });
    if (outcome === 'sent') {
      setChoices({});
      setEvidenceId('');
      setReason('');
    }
  };

  return (
    <section className="wr-block isa-block" aria-label="Duplicates">
      <h3 className="wr-head">Rows to resolve</h3>
      <ul className="isa-list">
        {open.map((r) => (
          <li key={r.key} className="isa-row">
            <div className="isa-facts">
              <strong id={`isa-dup-${r.key}`}>{nameOf(r.key)}</strong>
              <span>{codeText(r.relationship)}</span>
              {!named && <span>{amountText(r.amount, r.unit)}</span>}
            </div>
            <Segmented labelledBy={`isa-dup-${r.key}`} options={[...TREATMENTS]} value={choices[r.key]} onChange={(v) => setChoices({ ...choices, [r.key]: v })} phone={phone} />
          </li>
        ))}
        {done.map((r) => (
          <li key={r.key} className="isa-row">
            <div className="isa-facts">
              <strong>{nameOf(r.key)}</strong>
              <span>{codeText(r.relationship)}</span>
              {!named && <span>{amountText(r.amount, r.unit)}</span>}
              <span>{settled[r.duplicate_state] ?? codeText(r.duplicate_state)}</span>
              {r.duplicate_resolution_evidence_id !== null && <span>{readback.evidence.find((e) => e.id === r.duplicate_resolution_evidence_id)?.label ?? 'Evidence recorded'}</span>}
            </div>
          </li>
        ))}
      </ul>
      {gone.length > 0 && <p className="wr-line">Your choice for {gone.map(nameOf).join(', ')} was dropped because that row is no longer waiting.</p>}
      {noEvidence ? (
        <p className="wr-line">{NO_EVIDENCE_SETTLE}</p>
      ) : (
        <>
          <Select label="Evidence" hint="The record this rests on" placeholder="Choose the evidence" options={evidenceOptions(proof)} value={evidenceId || undefined} onChange={setEvidenceId} />
          <TextArea label="Reason" hint="Needed to settle these rows" limit={REASON_LIMIT} value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || gate !== null} busy={busy && send.pending === command.id && !send.lockedReason(command.id)} busyLabel="Working…" reason={gate} onClick={() => void submit()}>
              Save and prepare again
            </Button>
          </div>
        </>
      )}
      {notice}
    </section>
  );
}

function ExportForm({ readback, nameOf, named, command, send, phone, busy, onPress, notice }: RowsProps) {
  const [kind, setKind] = useState<Kind | undefined>(undefined);
  const [evidenceId, setEvidenceId] = useState('');
  const chosen = readback.evidence.find((e) => String(e.id) === evidenceId);
  const rows = (readback.income?.rows ?? []).filter((r) => r.relationship === kind);
  // the total is the backend's own for that kind; the page adds nothing up
  const total = kind ? (kind === 'additive' ? readback.result?.additive_total : readback.result?.reclassification_total) : undefined;
  const locked = lockReason(command, send);
  const gate = locked ?? (!kind ? NEED_KIND : !chosen ? NEED_EVIDENCE : null);
  const noEvidence = readback.evidence.length === 0;

  const submit = async () => {
    if (!kind || !chosen || gate !== null) return;
    const outcome = await onPress({ schedule_id: readback.schedule_id, kind, evidence_id: chosen.id });
    if (outcome === 'sent') {
      setKind(undefined);
      setEvidenceId('');
    }
  };

  return (
    <section className="wr-block isa-block" aria-label="Export as an adjustment">
      <h3 className="wr-head">Export as an adjustment</h3>
      <span className="wr-sub" id="isa-export-kind">
        Kind of adjustment
      </span>
      <Segmented labelledBy="isa-export-kind" options={[...KINDS]} value={kind} onChange={setKind} phone={phone} />
      {kind && (
        <div className="isa-kind">
          {rows.length > 0 && (
            <ul className="isa-list">
              {rows.map((r) => (
                <li key={r.key} className="isa-facts">
                  <strong>{nameOf(r.key)}</strong>
                  {!named && <span>{amountText(r.amount, r.unit)}</span>}
                </li>
              ))}
            </ul>
          )}
          <p className="wr-line">
            Total from the schedule: {amountText(total, readback.result?.target_unit) || UNKNOWN}
          </p>
        </div>
      )}
      {noEvidence ? (
        <p className="wr-line">{NO_EVIDENCE_EXPORT}</p>
      ) : (
        <>
          <Select label="Evidence" hint="The record this rests on" placeholder="Choose the evidence" options={evidenceOptions(readback.evidence)} value={evidenceId || undefined} onChange={setEvidenceId} />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || gate !== null} busy={busy && send.pending === command.id && !send.lockedReason(command.id)} busyLabel="Working…" reason={gate} onClick={() => void submit()}>
              Export adjustment
            </Button>
          </div>
        </>
      )}
      {notice}
    </section>
  );
}

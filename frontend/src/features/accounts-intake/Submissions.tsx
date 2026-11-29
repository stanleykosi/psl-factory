'use client';

// F-105: the submissions of one project, newest first. Which board a submission shows is the server's flags and lists: findings with
// no source is held, `can_confirm_units` shows the unit form, `successor_id` is read only, `source_id` with no `work_id` can start the
// line. The page derives nothing from the status text and prints no count the response does not carry as a list length.
import Link from 'next/link';
import { useState } from 'react';

import { Button, Callout, RadioGroup, Select, Tag, TextArea, TextField } from '@/components';

import { emptyUnits, extractLabel, findingRows, findingsLine, isHeld, statusWord, TEXT, unitOptions, unitsHeld, type IntakeRead, type Submission, type UnitsForm } from './model';
import type { Notice, Outcome } from './useIntake';

export function Findings({ submission }: { submission: Pick<Submission, 'findings' | 'finding_details'> }) {
  const rows = findingRows(submission);
  if (rows.length === 0) return null;
  return (
    <ul className="ai-findings" aria-label="Findings">
      {rows.map((r) => (
        <li key={r.key}>
          {r.code && <code className="ai-code">{r.code}</code>}
          <span className="ai-msg">{r.message}</span>
          {r.where && <span className="ai-where">{r.where}</span>}
        </li>
      ))}
    </ul>
  );
}

type Ops = { busy: string | null; locked: ReadonlySet<string>; notice: Notice | null; started: Record<number, number>; confirmUnits: (id: number, f: UnitsForm) => Promise<Outcome>; startLine: (sourceId: number, reference: string) => Promise<Outcome>; onCorrect: () => void };

function UnitsBlock({ s, intake, currency, ops }: { s: Submission; intake: IntakeRead; currency: string | null; ops: Ops }) {
  const [form, setForm] = useState(emptyUnits);
  const scope = `units-${s.id}`;
  const held = unitsHeld(form);
  const locked = ops.locked.has(scope);
  const reason = locked ? 'Check the page before trying again.' : held;
  const mine = ops.notice?.scope === scope ? ops.notice : null;
  const options = intake.extracts.map((e) => ({ value: String(e.id), label: extractLabel(e) }));
  return (
    <form
      className="ai-form"
      aria-label={`Confirm the units of submission ${s.id}`}
      onSubmit={(ev) => {
        ev.preventDefault();
        if (held === null && !locked && ops.busy === null) void ops.confirmUnits(s.id, form);
      }}
    >
      <h4 className="ai-sub">Confirm the units</h4>
      <RadioGroup legend="What unit are the amounts in?" options={unitOptions(currency)} value={form.unit || undefined} onChange={(v) => setForm({ ...form, unit: v })} error={mine?.fields.unit} />
      {options.length === 0 ? (
        <p className="ai-note">{TEXT.noEvidence}</p>
      ) : (
        <Select label="Evidence" hint={TEXT.unitsHelp} placeholder="Choose the evidence" options={options} value={form.evidenceId || undefined} onChange={(v) => setForm({ ...form, evidenceId: v })} error={mine?.fields.evidence_id} />
      )}
      <TextArea label="Note" value={form.note} onChange={(ev) => setForm({ ...form, note: ev.target.value })} error={mine?.fields.note} />
      <p className="ai-note">{TEXT.unitsNote}</p>
      {mine && <Callout kind={mine.kind === 'error' ? 'problem' : 'success'}>{mine.text}</Callout>}
      <div className="ai-buttons">
        <Button type="submit" busy={ops.busy === scope} busyLabel="Sending…" disabled={ops.busy !== null || locked || held !== null} reason={options.length === 0 ? TEXT.noEvidence : reason}>
          Confirm units
        </Button>
      </div>
    </form>
  );
}

function StartBlock({ s, ops }: { s: Submission; ops: Ops }) {
  const sourceId = s.source_id as number;
  const [reference, setReference] = useState(`Management accounts, submission ${s.id}`);
  const scope = `start-${sourceId}`;
  const locked = ops.locked.has(scope);
  const held = reference.trim() === '' || reference.length > 160 ? 'Give a reference of up to 160 characters.' : null;
  const mine = ops.notice?.scope === scope ? ops.notice : null;
  const workId = s.work_id ?? ops.started[sourceId] ?? null;
  return (
    <form
      className="ai-form"
      aria-label={`Start management accounts from submission ${s.id}`}
      onSubmit={(ev) => {
        ev.preventDefault();
        if (held === null && !locked && ops.busy === null) void ops.startLine(sourceId, reference);
      }}
    >
      {workId === null && <TextField label="Reference" maxLength={160} value={reference} onChange={(ev) => setReference(ev.target.value)} error={mine?.fields.reference} />}
      {mine && <Callout kind={mine.kind === 'error' ? 'problem' : 'success'}>{mine.text}</Callout>}
      <div className="ai-buttons">
        {workId === null ? (
          <Button type="submit" busy={ops.busy === scope} busyLabel="Starting…" disabled={ops.busy !== null || locked || held !== null} reason={locked ? 'Check the page before trying again.' : held}>
            Start management accounts
          </Button>
        ) : (
          <Link className="psl-link" href={`/work/${workId}`}>
            Open the work
          </Link>
        )}
      </div>
    </form>
  );
}

export function SubmissionCard({ s, intake, currency, ops }: { s: Submission; intake: IntakeRead; currency: string | null; ops: Ops }) {
  const held = isHeld(s);
  const rows = findingRows(s);
  const replaced = s.successor_id !== null;
  return (
    <li id={`submission-${s.id}`} className="ai-card">
      <div className="ai-cardhead">
        <h3 className="ai-title">Submission {s.id}</h3>
        <Tag tone={replaced ? 'neutral' : held ? 'person' : s.source_id !== null ? 'done' : 'neutral'}>{statusWord(s.status)}</Tag>
      </div>
      {replaced && (
        <p className="ai-line">
          {TEXT.replaced}. <a href={`#submission-${s.successor_id}`}>See submission {s.successor_id}</a>
        </p>
      )}
      {held && !replaced && (
        <>
          <h4 className="ai-sub">{TEXT.heldHead}</h4>
          <p className="ai-line">{findingsLine(rows.length)}</p>
        </>
      )}
      {replaced && ops.notice?.scope === `units-${s.id}` && ops.notice.kind === 'success' && <Callout kind="success">{ops.notice.text}</Callout>}
      <Findings submission={s} />
      {held && !replaced && (
        <div className="ai-buttons">
          <Button kind="secondary" onClick={ops.onCorrect}>
            Upload a corrected file
          </Button>
        </div>
      )}
      {s.can_confirm_units && !replaced && <UnitsBlock s={s} intake={intake} currency={currency} ops={ops} />}
      {!replaced && s.source_id !== null && <StartBlock s={s} ops={ops} />}
      {!replaced && s.work_id !== null && s.source_id === null && (
        <Link className="psl-link" href={`/work/${s.work_id}`}>
          Open the work
        </Link>
      )}
    </li>
  );
}

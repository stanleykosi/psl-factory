'use client';

// Line 8: the minutes page's own controls (the adapter's `Actions` slot). Tola reads the notes and suggests the summary, decisions and
// actions (9 Dec 2026); the PM keeps, edits or removes each one, adds more by hand (or types them all when the client sent the actions)
// and confirms: nothing is recorded before that. Owners are picked from the project's people or named as a client attendee, dates use
// DateField, the action reference is automatic. The PM sends client minutes for
// review, and, where sending is not set up, records that they were sent and any answer. The PMO Lead approves or returns.
// Which control is drawn is only what the read lists; the server decides who may act.
import { useEffect, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { AgentAvatar, Button, Callout, Checkbox, DateField, Select, TextArea, TextField, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { CLIENT_OWNER, CLIENT_OWNER_LABEL, dueInstant, heldReason, HOW, IDS, instant, KINDS, NOTE_LIMIT, openingRows, tolaLine, type ActionRow, type DecisionRow, type Readback } from './minutesModel';

type Person = { id: number; label: string };
const today = () => new Date().toISOString().slice(0, 10);
const set = <T,>(rows: T[], i: number, change: Partial<T>) => rows.map((r, j) => (j === i ? { ...r, ...change } : r));
const without = <T,>(rows: T[], i: number) => rows.filter((_, j) => j !== i);

function ConfirmForm({ readback, ctx, commands, send }: Pick<LineActionsProps<Readback>, 'readback' | 'ctx' | 'commands'> & { send: ReturnType<typeof useWorkCommand> }) {
  const earlier = readback.earlier;
  const tola = readback.tola;
  const opening = openingRows(readback);
  const [people, setPeople] = useState<{ participants: Person[]; owners: Person[] } | null>(null);
  const [kind, setKind] = useState(earlier?.kind ?? 'status');
  const [when, setWhen] = useState(tola.held_at ?? '');
  const [purpose, setPurpose] = useState(earlier?.purpose ?? tola.purpose ?? '');
  const [summary, setSummary] = useState(earlier?.summary ?? tola.summary ?? '');
  const [present, setPresent] = useState<number[]>(earlier?.participant_ids ?? []);
  const [decisions, setDecisions] = useState<DecisionRow[]>(opening.decisions);
  const [actions, setActions] = useState<ActionRow[]>(opening.actions);
  const confirm = commands.find((c) => c.id === IDS.confirm);

  useEffect(() => {
    let live = true;
    call(liveApi.GET('/api/v1/projects/{case_id}/meetings/options', { params: { path: { case_id: ctx.caseId } } }))
      .then((data) => live && setPeople({ participants: data.participants, owners: data.owners }))
      .catch(() => live && setPeople({ participants: [], owners: [] }));
    return () => {
      live = false;
    };
  }, [ctx.caseId]);

  const usable = decisions.filter((d) => d.text.trim() !== '');
  const doneActions = actions.filter((a) => a.description.trim() !== '');
  const held = heldReason({ when, purpose, summary, decisions, actions });

  const submit = () => {
    if (!confirm || held) return;
    void send.run(confirm, {
      minutes: {
        kind,
        occurred_at: instant(when),
        purpose: purpose.trim(),
        summary: summary.trim(),
        participant_ids: present,
        decisions: usable.map((d) => ({ text: d.text.trim(), evidence_id: readback.notes_evidence_id, change_evidence_id: null })),
        actions: doneActions.map((a) => ({
          description: a.description.trim(),
          owner_id: a.owner && a.owner !== CLIENT_OWNER ? Number(a.owner) : null,
          ...(a.owner === CLIENT_OWNER ? { client_owner: a.client.trim() } : {}),
          due_at: a.due ? dueInstant(a.due) : null,
          evidence_id: readback.notes_evidence_id,
        })),
      },
    });
  };
  const ownerOptions = [...(people?.owners ?? []).map((p) => ({ value: String(p.id), label: p.label })), { value: CLIENT_OWNER, label: CLIENT_OWNER_LABEL }];
  const existing = readback.actions.length;
  const quoted = (quote?: string) => quote && <p className="wr-line">Tola suggested this. From the notes: “{quote}”</p>;

  return (
    <section className="wr-block" aria-label="Confirm the minutes" id="station-minutes">
      <h3 className="wr-head">Confirm the decisions and actions</h3>
      <p className="wr-line">
        {tola.state === 'ready' && <AgentAvatar agent="tola" size={20} />} {tolaLine(tola)}
      </p>
      <Select label="Kind of meeting" options={KINDS} value={kind} onChange={setKind} placeholder="Choose" />
      <DateField label="When it was held" time value={when} onChange={setWhen} />
      <TextField label="What the meeting was about" value={purpose} maxLength={240} onChange={(e) => setPurpose(e.target.value)} />
      <TextArea label="Summary" limit={16000} value={summary} onChange={(e) => setSummary(e.target.value)} />
      {people && people.participants.length > 0 && (
        <fieldset className="wr-block">
          <legend className="wr-head">Who was there</legend>
          {people.participants.map((p) => (
            <Checkbox key={p.id} label={p.label} checked={present.includes(p.id)} onChange={(e) => setPresent((now) => (e.target.checked ? [...now, p.id] : now.filter((x) => x !== p.id)))} />
          ))}
        </fieldset>
      )}
      <h4 className="wr-head">Decisions</h4>
      {decisions.map((d, i) => (
        <div key={i} className="wr-block">
          <TextArea label={`Decision ${i + 1}`} limit={2000} value={d.text} onChange={(e) => setDecisions((rows) => set(rows, i, { text: e.target.value }))} />
          {quoted(d.quote)}
          <div className="wr-buttons">
            <Button kind="secondary" aria-label={`Remove decision ${i + 1}`} onClick={() => setDecisions((rows) => without(rows, i))}>
              Remove
            </Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => setDecisions((rows) => [...rows, { text: '' }])}>
          Add a decision
        </Button>
      </div>
      <h4 className="wr-head">Actions{existing > 0 ? ` (${existing} already in the action list)` : ''}</h4>
      <p className="wr-line">If the client sent you the actions, add them here yourself.</p>
      {actions.map((a, i) => (
        <div key={i} className="wr-block">
          <TextField label={`Action ${i + 1}`} value={a.description} maxLength={1000} onChange={(e) => setActions((rows) => set(rows, i, { description: e.target.value }))} />
          <Select label="Owner" optional options={ownerOptions} value={a.owner || undefined} onChange={(v) => setActions((rows) => set(rows, i, { owner: v }))} placeholder="Choose the owner" />
          {a.owner === CLIENT_OWNER && <TextField label="Client attendee’s name" value={a.client} maxLength={160} onChange={(e) => setActions((rows) => set(rows, i, { client: e.target.value }))} />}
          <DateField label="Due" optional value={a.due} today={today()} onChange={(v) => setActions((rows) => set(rows, i, { due: v }))} />
          {quoted(a.quote)}
          <div className="wr-buttons">
            <Button kind="secondary" aria-label={`Remove action ${i + 1}`} onClick={() => setActions((rows) => without(rows, i))}>
              Remove
            </Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => setActions((rows) => [...rows, { description: '', owner: '', client: '', due: '' }])}>
          Add an action
        </Button>
      </div>
      <div className="wr-buttons">
        <Button kind="primary" disabled={send.busy || !confirm || held !== null || !!confirm?.disabledReason} reason={held ?? confirm?.disabledReason ?? send.lockedReason(IDS.confirm)} busy={send.pending === IDS.confirm} busyLabel="Working…" onClick={submit}>
          Confirm the minutes
        </Button>
      </div>
    </section>
  );
}

export function MinutesActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const [to, setTo] = useState('');
  const [how, setHow] = useState('email');
  const [where, setWhere] = useState('');
  const [sentOn, setSentOn] = useState(today());
  const [answer, setAnswer] = useState('');
  const [answeredOn, setAnsweredOn] = useState(today());
  const cmd = (id: string) => commands.find((c) => c.id === id);
  const requestReview = cmd(IDS.requestReview);
  const review = cmd(IDS.review);
  const sent = cmd(IDS.sent);
  const answerCmd = cmd(IDS.answer);
  const failure = send.notice?.kind === 'error' ? send.notice : null;
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);

  return (
    <div className="wr-actions">
      {readback.can_confirm && <ConfirmForm key={readback.extraction_id ?? 'typed'} readback={readback} ctx={ctx} commands={commands} send={send} />}
      {requestReview && readback.document?.can_request_review && (
        <div className="wr-buttons">
          <Button kind="primary" disabled={send.busy || !!requestReview.disabledReason} reason={requestReview.disabledReason ?? send.lockedReason(requestReview.id)} busy={send.pending === requestReview.id} busyLabel="Working…" onClick={() => void send.run(requestReview)}>
            Send to the PMO Lead for review
          </Button>
        </div>
      )}
      {review && readback.review.can_review && (
        <section className="wr-block" aria-label="Review the minutes">
          <h3 className="wr-head">Your review</h3>
          <TextArea label="Note (needed to approve or return)" limit={NOTE_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="wr-buttons">
            {readback.review.verdicts.includes('approve') && (
              <Button kind="primary" disabled={send.busy || note.trim() === ''} reason={note.trim() === '' ? 'Add a note' : null} busy={send.pending === review.id} busyLabel="Working…" onClick={() => void send.run(review, { verdict: 'approve', note: note.trim() }).then((o) => o === 'sent' && setNote(''))}>
                Approve
              </Button>
            )}
            {readback.review.verdicts.includes('return') && (
              <Button kind="secondary" disabled={send.busy || note.trim() === ''} reason={note.trim() === '' ? 'Add a note' : null} onClick={() => void send.run(review, { verdict: 'return', note: note.trim() }).then((o) => o === 'sent' && setNote(''))}>
                Return for changes
              </Button>
            )}
          </div>
        </section>
      )}
      {sent && readback.sending.can_record_sent && (
        <section className="wr-block" aria-label="Record that the minutes were sent" id="station-send">
          <h3 className="wr-head">Record that the minutes were sent to the client</h3>
          <p className="wr-line">Sending from the factory is not set up for this project. Send the reviewed minutes yourself, then record it here.</p>
          <TextField label="Who it was sent to" value={to} maxLength={160} onChange={(e) => setTo(e.target.value)} />
          <Select label="How" options={HOW} value={how} onChange={setHow} placeholder="Choose" />
          <TextField label="Where (address, link or place)" optional value={where} maxLength={300} onChange={(e) => setWhere(e.target.value)} />
          <DateField label="Date sent" value={sentOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date sent can’t be in the future' : undefined)} onChange={setSentOn} />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || to.trim() === '' || sentOn === ''} reason={to.trim() === '' ? 'Say who it was sent to' : send.lockedReason(sent.id)} busy={send.pending === sent.id} busyLabel="Working…" onClick={() => void send.run(sent, { sent_to: to.trim(), how, ...(where.trim() ? { where: where.trim() } : {}), sent_on: sentOn })}>
              Record that it was sent
            </Button>
          </div>
        </section>
      )}
      {!readback.sending.can_record_sent && readback.sending.record_reason && readback.sending.mode === 'record' && !readback.sending.sent && readback.review.history.length > 0 && <p className="wr-line">{readback.sending.record_reason}</p>}
      {answerCmd && readback.sending.can_record_answer && (
        <section className="wr-block" aria-label="Record the client’s answer">
          <h3 className="wr-head">The client’s answer (optional)</h3>
          <TextArea label="What the client said" limit={2000} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <DateField label="Date of the answer" value={answeredOn} today={today()} unavailable={(iso) => (iso > today() ? 'The date can’t be in the future' : undefined)} onChange={setAnsweredOn} />
          <div className="wr-buttons">
            <Button kind="secondary" disabled={send.busy || answer.trim() === ''} reason={answer.trim() === '' ? 'Write the answer' : null} busy={send.pending === answerCmd.id} busyLabel="Working…" onClick={() => void send.run(answerCmd, { answer: answer.trim(), answered_on: answeredOn }).then((o) => o === 'sent' && setAnswer(''))}>
              Record the answer
            </Button>
          </div>
        </section>
      )}
      {failure && (
        <Callout kind="problem">
          {failure.text}
          {failure.detail && <> {failure.detail}</>}
        </Callout>
      )}
    </div>
  );
}

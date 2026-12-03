'use client';

// F-122: the leadership report's own controls, drawn under its sections (the adapter's `Actions` slot): the review decision
// (Approve and send, Return with a note, Refuse) and "Edit the report". Which verdicts are offered and whether the draft can be
// corrected are the readback's answers; the page has no rule about who may act. Sending, locking and error words are
// useWorkCommand's, with the report's own words for the three answers a person must read differently. Nothing is said as done
// from the answer to a press: the sections and the state change only when the re-read shows it.
import { useState } from 'react';

import { Button, Callout, TextArea, TextField } from '@/components';
import { WORK_COMMAND_TEXT, useWorkCommand } from '@/features/workspace/useWorkCommand';
import type { LineActionsProps } from '@/features/workspace/adapter';

import { StaffRecordsSteps } from '@/features/staff-records/StaffRecordsSteps';

import { correctionSections, correctionSelection, draftSections, IDS, NOTE_LIMIT, REASON_LIMIT, SECTION_LIMIT, sectionName, TEXT, VERDICTS, type LeadershipReadback, type Verdict } from './model';

const cited = (n: number) => `${n} ${n === 1 ? 'record' : 'records'} cited`;

export function LeadershipActions({ readback: report, ctx, commands, reload, onAccessLost }: LineActionsProps<LeadershipReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const [noteError, setNoteError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [reason, setReason] = useState('');
  const [last, setLast] = useState<'review' | 'correct' | null>(null);

  const review = commands.find((c) => c.id === IDS.review);
  const correct = commands.find((c) => c.id === IDS.correct);
  const offered = VERDICTS.filter(([verdict]) => report.review_verdicts.includes(verdict));
  const sections = draftSections(report);
  // a null revision on the item means the page has no version to send with: nothing is pressed (useWorkCommand skips it)
  const decideReason = review ? (review.disabledReason ?? (ctx.revision === null ? TEXT.noDecide : (send.lockedReason(review.id) ? TEXT.checkedWhat : null))) : TEXT.noDecide;
  const correctReason = correct ? (correct.disabledReason ?? (ctx.revision === null ? TEXT.noCorrect : (send.lockedReason(correct.id) ? TEXT.checkedWhat : null))) : TEXT.noCorrect;
  const text = (key: string, was: string) => texts[key] ?? was;
  const fieldError = (key: string, value: string) => (value.length > SECTION_LIMIT ? `${sectionName(key)} is over ${SECTION_LIMIT} characters.` : null);
  const reasonError = reason.trim() === '' ? 'Say why you are changing it.' : reason.length > REASON_LIMIT ? `The reason is over ${REASON_LIMIT} characters.` : null;
  const formError = (sections ?? []).map((s) => fieldError(s.key, text(s.key, s.text))).find(Boolean) ?? reasonError;

  const decide = async (verdict: Verdict) => {
    if (!review || decideReason !== null) return;
    if (verdict !== 'approve' && note.trim() === '') {
      setNoteError('Write a note first.');
      return;
    }
    setNoteError(null);
    setLast('review');
    // the note is kept when the press is refused and cleared only when the write was accepted
    if ((await send.run(review, { verdict, note })) === 'sent') setNote('');
  };
  const save = async () => {
    if (!correct || correctReason !== null || formError || !sections) return;
    setLast('correct');
    const typed = Object.fromEntries(sections.map((s) => [s.key, text(s.key, s.text)]));
    if ((await send.run(correct, { reason, selection: correctionSelection(report), sections: correctionSections(report, typed) })) === 'sent') {
      setEditing(false);
      setTexts({});
      setReason('');
    }
  };

  // the report's own words for the answers that need them; any other problem reads as useWorkCommand says it
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const words = (() => {
    if (!notice) return null;
    const deciding = last === 'review';
    if (notice.text === WORK_COMMAND_TEXT.changed) return { text: deciding ? TEXT.decideChanged : TEXT.editChanged };
    if (notice.text === WORK_COMMAND_TEXT.uncertain && deciding) return { text: TEXT.decideLocked };
    // a 403 never shows the server's reason
    if (notice.text === 'You can’t do this.') return { text: deciding ? TEXT.decideDenied : 'You can’t edit this report.' };
    // a refused field shows the first field message
    if (notice.detail) return { text: notice.detail };
    return { text: notice.text };
  })();
  const changed = notice?.text === WORK_COMMAND_TEXT.changed && last === 'review';

  return (
    <div className="wr-actions">
      {offered.length > 0 && review && (
        <section className="wr-block" aria-label="Your review">
          <h3 className="wr-head">Your review</h3>
          <p className="wr-line">{TEXT.approving}</p>
          <TextArea label="Note" hint={TEXT.noteHint} limit={NOTE_LIMIT} value={note} error={noteError ?? undefined} onChange={(e) => setNote(e.target.value)} />
          <div className="wr-buttons">
            {offered.map(([verdict, label]) => (
              <Button key={verdict} kind={verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary'} disabled={send.busy || decideReason !== null} busy={send.pending === review.id && last === 'review' && decideReason === null} busyLabel="Working…" reason={decideReason} onClick={() => void decide(verdict)}>
                {label}
              </Button>
            ))}
          </div>
        </section>
      )}
      {offered.length === 0 && changed && note.trim() !== '' && <TextArea label="Your unsent note" readOnly value={note} onChange={() => undefined} />}
      {report.can_correct && sections && correct && !editing && (
        <section className="wr-block" aria-label="Edit the report">
          <Button kind="secondary" onClick={() => setEditing(true)} disabled={send.busy || correctReason !== null} reason={correctReason}>
            Edit the report
          </Button>
        </section>
      )}
      {report.can_correct && sections && correct && editing && (
        <section className="wr-block" aria-label="Edit the report">
          <h3 className="wr-head">Edit the report</h3>
          {sections.map((s) => (
            <div key={s.key}>
              <TextArea label={sectionName(s.key)} limit={SECTION_LIMIT} value={text(s.key, s.text)} error={fieldError(s.key, text(s.key, s.text)) ?? undefined} onChange={(e) => setTexts({ ...texts, [s.key]: e.target.value })} />
              <p className="wr-line">{cited(s.evidence_ids.length)}</p>
            </div>
          ))}
          <TextField label="Reason for the change" value={reason} error={reasonError && last === 'correct' ? reasonError : undefined} maxLength={REASON_LIMIT + 1} onChange={(e) => setReason(e.target.value)} />
          <div className="wr-buttons">
            <Button kind="primary" disabled={send.busy || correctReason !== null || formError !== null} busy={send.pending === correct.id} busyLabel="Working…" reason={correctReason ?? (formError ? formError : null)} onClick={() => void save()}>
              Save changes
            </Button>
            <Button
              kind="secondary"
              disabled={send.busy}
              onClick={() => {
                setEditing(false);
                setTexts({});
                setReason('');
              }}
            >
              Cancel
            </Button>
          </div>
        </section>
      )}
      {words && (
        <Callout kind="problem">
          <span role="alert">{words.text}</span>
        </Callout>
      )}
      <StaffRecordsSteps staff={report.staff} commands={commands} send={send} />
    </div>
  );
}

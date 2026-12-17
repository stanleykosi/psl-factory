'use client';

// 7 Dec 2026 (STATION-f-clientsigns): the Client signs station. The PM records what the client did with the SOW: Signed, Asked for changes or
// Declined, with the signer's name and title, the date, and the file the client returned (outside proof, uploaded here). It writes the project's
// exact client-response record (POST /projects/{case_id}/commercial-response, action witness), never anything else; the two signature records and
// the signed baseline stay in the reference drawer's response panel. Who may record it is the read's `can_record`.
import { useEffect, useMemo, useState, type ReactNode } from 'react';

import { call, liveApi } from '@/api/client';
import { DateField, formatDate, formatDayTime, Icon, Tag, TextArea, TextField, UNKNOWN, useIsPhone, useToastWhen } from '@/components';
import { commercialCommands, type CommercialDesk } from '@/features/response/commercialModel';
import { DocumentReview } from '@/features/pmo-documents/DocumentReview';
import { EvidencePicker } from '@/features/workspace/EvidencePicker';
import type { UploadedFile } from '@/features/workspace/evidence';
import type { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, StationLayout } from '@/features/work-item/live/StationLayout';

import { amountOf, naira } from './receipt';
import { ReferenceRow } from './ReferenceDrawer';
import type { SowRead } from './sow';
import { SentLine, SowSentForm } from './SowSentStep';
import { stationFormId } from './stationPage';

type Outcome = 'signed' | 'changes_requested' | 'declined';
const CHOICES: { key: Outcome; title: string; hint: string }[] = [
  { key: 'signed', title: 'Signed', hint: 'The client signed the SOW' },
  { key: 'changes_requested', title: 'Asked for changes', hint: 'The client wants edits first' },
  { key: 'declined', title: 'Declined', hint: 'The client will not sign' },
];
const BUTTON: Record<Outcome, string> = { signed: 'Record signature', changes_requested: 'Record the changes asked for', declined: 'Record the decline' };
const DONE = 'The client’s response is recorded.';

/** The date the client gave as the moment of the response: now for today, otherwise the end of that day. Never after now. */
export function respondedAt(day: string, now = new Date()): string {
  const end = new Date(`${day}T23:59:59`);
  return (Number.isNaN(end.getTime()) || end > now ? now : end).toISOString();
}

type Props = { d: SowRead; pdfLink: ReactNode; caseId: string; send: ReturnType<typeof useWorkCommand> };

export function ClientSignsStation({ d, pdfLink, caseId, send }: Props) {
  const phone = useIsPhone();
  const [desk, setDesk] = useState<CommercialDesk | null>(null);
  const [again, setAgain] = useState(0);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [name, setName] = useState('');
  const [title, setTitle] = useState('');
  const [day, setDay] = useState('');
  const [file, setFile] = useState<UploadedFile | null>(null);
  const [note, setNote] = useState('');
  useToastWhen(send.notice?.kind === 'success' ? DONE : null);

  // the response panel's own read (who may record it, what the client was sent); read again whenever the line is read again
  useEffect(() => {
    let active = true;
    call(liveApi.GET('/api/v1/projects/{case_id}/commercial-response', { params: { path: { case_id: caseId } } }))
      .then((r) => active && r && typeof r.can_record === 'boolean' && setDesk(r))
      .catch(() => active && setDesk(null));
    return () => {
      active = false;
    };
  }, [caseId, d, again]);

  // the response panel's own "no proof file on file" and "record it on Client signs" holds do not apply here: this is that page, and the file is uploaded on it
  const command = useMemo(() => {
    const found = desk ? commercialCommands(desk, { caseId }).find((c) => c.id === 'commercial-response.witness') : undefined;
    return found && /proof file|Client signs page/.test(found.disabledReason ?? '') ? { ...found, disabledReason: undefined } : found;
  }, [desk, caseId]);
  const recorded = desk?.witness ?? null;
  const signedAlready = d.stations.find((s) => s.key === 'signs')?.status === 'done';
  const canRecord = desk?.can_record === true && !signedAlready;
  // 8 Dec 2026: step 1. How the exact current SOW version reached the client: the factory's receipt or the PM's record of the send.
  const sowSend = desk?.sow_send ?? null;
  const sent = sowSend?.sent ?? null;
  const manual = sowSend?.mode === 'manual';
  const signed = outcome === 'signed';
  const held =
    !desk ? 'Reading the client’s response.'
    : !canRecord ? (signedAlready ? 'The client’s signature is already recorded.' : 'Only the project’s PM records the client’s response.')
    : !sent ? (manual ? 'Record that the SOW was sent first.' : 'The SOW has not been sent to the client yet.')
    : outcome === null ? 'Choose what the client did.'
    : !name.trim() ? 'The name of the person who answered is needed.'
    : signed && !title.trim() ? 'The signer’s title is needed.'
    : !day ? 'The date is needed.'
    : !file ? (signed ? 'The signed SOW is needed.' : 'The file the client sent is needed.')
    : !signed && !note.trim() ? (outcome === 'declined' ? 'The reason is needed: the project closes with it.' : 'The client’s notes are needed.')
    : null;
  const reason = held ?? (command ? (command.disabledReason ?? send.lockedReason(command.id)) : 'Not available yet.');
  const press = async () => {
    if (!command || outcome === null || !sent || !file) return;
    const result = await send.run(command, {
      receipt_id: sent.receipt_id,
      ...(sent.record_id !== null ? { sent_id: sent.record_id } : {}),
      client_name: name.trim(),
      ...(title.trim() ? { client_title: title.trim() } : {}),
      responded_at: respondedAt(day),
      outcome,
      genuine: true,
      proof_ids: [file.upload_id],
      note: signed ? `Signed by ${name.trim()}${title.trim() ? `, ${title.trim()}` : ''}, on ${formatDate(day)}.` : note.trim(),
      party_ref: null,
    });
    if (result === 'sent') {
      setAgain((n) => n + 1);
      setFile(null);
    }
  };

  const stages = d.split?.billing_stages ?? [];
  const price = amountOf(d.total);
  const stagesText = stages.length > 0 ? stages.map((s) => s.percent).join(' / ') : 'Not proposed';
  const choice = (c: (typeof CHOICES)[number]) => (
    <label key={c.key} className={outcome === c.key ? 'sl-choice sl-choice--on' : 'sl-choice'}>
      {/* eslint-disable-next-line no-restricted-syntax -- the board's three answer cards keep the choice on the card; the shared RadioGroup cannot draw a card */}
      <input type="radio" name="client-response" value={c.key} checked={outcome === c.key} disabled={!canRecord || locked} onChange={() => setOutcome(c.key)} />
      <span>
        <strong>{c.title}</strong>
        <span>{c.hint}</span>
      </span>
    </label>
  );
  const card = (label: string, body: ReactNode) => (phone ? <section className="sl-card"><span className="sl-label">{label}</span>{body}</section> : body);
  const returned = outcome === null || signed ? 'If signed · what the client returned' : 'What the client sent';

  const locked = !sent;   // step 2 stays shut until step 1 is done
  const step1 = !desk ? null : sent ? (
    <SentLine sent={sent} caseId={caseId} />
  ) : manual && sowSend?.can_record ? (
    <SowSentForm desk={desk} caseId={caseId} send={send} onRecorded={() => setAgain((n) => n + 1)} />
  ) : (
    <p className="wr-hint">{manual ? (sowSend?.record_reason ?? 'The project’s PM records that the SOW was sent.') : 'The factory sends the SOW to the client. It is not sent yet.'}</p>
  );

  const work = (
    <>
      {desk && (
        <>
          {!phone && (
            <div className="sl-colhead">
              <span>Step 1 · Send the SOW to the client</span>
              <span>{sent ? 'Done' : manual ? 'You send it, then record it' : 'The factory sends it'}</span>
            </div>
          )}
          {card('Step 1 · Send the SOW to the client', step1)}
          <DocumentReview checks={desk.document_checks} reload={() => setAgain((n) => n + 1)} />
        </>
      )}
      {!phone && (
        <div className="sl-colhead">
          <span>Step 2 · Choose one</span>
          <span>Signed starts the project</span>
        </div>
      )}
      {card(
        'Step 2 · What did the client do?',
        <fieldset className="sl-ro sl-choices sl-choices--3" disabled={!canRecord || locked}>
          <legend className="cmp-sr">What did the client do with the SOW?</legend>
          {CHOICES.map(choice)}
        </fieldset>,
      )}
      {recorded ? (
        <p className="wr-hint">
          {`Recorded: ${recorded.outcome === 'signed' ? 'signed' : recorded.outcome === 'declined' ? 'declined' : 'asked for changes'} by ${recorded.client_name}${recorded.client_title ? `, ${recorded.client_title}` : ''} · ${formatDayTime(recorded.responded_at)}.`}
        </p>
      ) : null}
      {canRecord && (
        <fieldset className="sl-ro" disabled={locked}>
          {!phone && (
            <div className="sl-colhead">
              <span>{returned}</span>
              <span>Outside proof · upload it here</span>
            </div>
          )}
          {card(
            returned,
            <>
              <div className="sl-signer">
                <TextField label="Signer’s name" value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
                <TextField label={signed || outcome === null ? 'Signer’s title' : 'Their title'} optional={outcome !== null && !signed} value={title} maxLength={160} onChange={(e) => setTitle(e.target.value)} />
                <DateField label={signed || outcome === null ? 'Date signed' : 'Date they answered'} value={day} onChange={setDay} unavailable={(iso) => (iso > new Date().toISOString().slice(0, 10) ? 'The client cannot have answered in the future.' : undefined)} />
              </div>
              <div className="sl-signer__file">
                <EvidencePicker caseId={caseId} value={file} onChange={setFile} accept={signed || outcome === null ? ['.pdf', '.docx'] : ['.pdf']} label={signed || outcome === null ? 'The signed SOW' : 'The client’s message (PDF)'} />
              </div>
              {outcome !== null && !signed && (
                <div className="sl-signer__file">
                  <TextArea label={outcome === 'declined' ? 'Why the client declined' : 'What the client wants changed'} limit={4000} value={note} onChange={(e) => setNote(e.target.value)} />
                </div>
              )}
            </>,
          )}
        </fieldset>
      )}
      {!canRecord && !recorded && <p className="wr-hint">{held === 'Reading the client’s response.' ? held : (d.next_step?.text ?? 'Waiting for the SOW to be sent and signed by the client.')}</p>}
      <p className="sl-foot">
        <strong>Asked for changes</strong> → the SOW goes back to Tola with the client’s notes. <strong>Declined</strong> → the project closes with the reason you give.
      </p>
    </>
  );

  return (
    <StationLayout
      id={stationFormId('signs')}
      label="Client signs"
      cards={phone}
      title={<span className="sl-work__who"><Icon name="doc" />What did the client do with the SOW?</span>}
      badge={canRecord && <Tag tone="person">YOUR TURN</Tag>}
      work={work}
      receipt={
        <Receipt
          title={phone ? 'What was signed' : 'Client signs · what was signed'}
          card
          held
          lead={
            phone ? undefined : (
              <div className="sl-receipt__row">
                <span className="sl-label">The SOW the client received</span>
                {pdfLink}
              </div>
            )
          }
          lines={[
            { key: 'price', label: 'Price', value: d.total ?? UNKNOWN },
            ...(phone
              ? [{ key: 'split', label: 'Billing split', value: stagesText }]
              : stages.map((s) => ({ key: `stage-${s.name}`, label: `Billing · ${s.name}`, value: price !== null && /^\d+(\.\d+)?$/.test(s.percent) ? naira(Math.round(price * Number(s.percent)) / 100) : `${s.percent}%` }))),
            { key: 'len', label: 'Timeline', value: d.estimates?.indicative_weeks ? `≈ ${d.estimates.indicative_weeks} weeks` : 'Not entered' },
          ]}
          action={canRecord ? { label: outcome ? BUTTON[outcome] : BUTTON.signed, onClick: () => void press(), reason, busy: send.pending === command?.id, busyLabel: 'Saving…', disabled: send.busy } : undefined}
          note={`Records your name and the time.${phone ? '' : ' The signed SOW stays in the project’s documents.'}`}
          reference={<ReferenceRow keys={['response', 'approvals']} />}
        >
          <div>
            <p className="sl-label">Next</p>
            <p className="sl-receipt__note"><strong>Signed →</strong> the project moves to Engagement and Planning, and Finance gets the billing split.</p>
          </div>
          {pdfLink && phone ? pdfLink : null}
        </Receipt>
      }
    />
  );
}

'use client';

// 5 Dec 2026: the commercial approval in its turn (PM, then PMO Lead, then Finance, then CEO) and the PMO Lead's SOW review, drawn under the
// approvals. Only a row the read says the person may decide gets buttons; the others are words. Results come from the re-read.
// 7 Dec 2026 (CON-SP-F, "Live receipt"): the Approvals and SOW review stations in the shared station layout. On the left what is being approved
// (read only) and the approvals in their turn; on the right the note and the buttons. A station that is not the one on screen draws nothing here.
import { useState } from 'react';

import { AgentAvatar, buttonClass, Icon, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction } from '@/features/work-item/live/StationLayout';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { approvalLine, DONE_WORDS, IDS, myTurn, NOTE_LIMIT, noteHeld, VERDICT_WORDS, type Decisions, type Verdict } from './commercialDecisions';
import { amountOf, naira } from './receipt';
import { ReferenceRow } from './ReferenceDrawer';
import { SowSectionList, sowSections, toggled } from './SowSections';
import { LEVEL_NAMES } from './sow';
import { stationFormId, useViewedStation } from './stationPage';
import { useStationReads } from './stationReads';

const VERDICTS: Verdict[] = ['approve', 'return', 'reject'];
// 7 Dec 2026 (STATION-f-sowreview): the SOW review's own words on its two buttons (it offers Approve and Return; the server still allows a refusal)
const REVIEW_WORDS: Partial<Record<Verdict, string>> = { approve: 'Approve for the client', return: 'Return with notes' };
const REVIEW_APPROVED_NOTE = 'Approved for the client.';
const APPROVED_NOTE = 'Approved.';
// the role as the other stations name it in a sentence: "the PM", "the PMO Lead", "Finance", "the CEO"
const roleWords = (role: string) => (role === 'Finance' ? role : `the ${role}`);

export function CommercialDecisionsActions({ readback: d, ctx, commands, reload, onAccessLost }: LineActionsProps<Decisions>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const [note, setNote] = useState('');
  // what the person pressed last, for the toast; and whether a press found the note missing (the words wait for a press)
  const [pressed, setPressed] = useState<Verdict | null>(null);
  const [asked, setAsked] = useState(false);
  // the board opens Overview and Out of scope; the lead opens any other section to read it
  const [secOpen, setSecOpen] = useState<number[]>([1, 9]);
  useToastWhen(send.notice?.kind === 'success' && pressed ? DONE_WORDS[pressed] : null);
  const decide = commands.find((c) => c.id === IDS.decide);
  const review = commands.find((c) => c.id === IDS.review);
  const turn = myTurn(d);
  const station = viewed ?? (decide ? 'approvals' : review ? 'review' : null);
  const reads = useStationReads(ctx.workId, d, station ?? '');
  if (station !== 'approvals' && station !== 'review') return null;
  // the SOW review asks for notes only when it is returned; an approval there is recorded with a plain line when none is written
  const reviewing = station === 'review';
  const press = async (command: NonNullable<typeof decide>, verdict: Verdict) => {
    // 10 Dec 2026 (finding 32): an approval needs no note at either station, the page says only return and refuse do
    const free = verdict === 'approve' && note.trim() === '';
    if (!free && noteHeld(note) !== null) {
      setAsked(true);
      return;
    }
    setPressed(verdict);
    if ((await send.run(command, { verdict, note: free ? (reviewing ? REVIEW_APPROVED_NOTE : APPROVED_NOTE) : note.trim() })) === 'sent') setNote('');
  };
  // an empty note is told only after a press; a note over the limit is told as it is typed
  const noteReason = note.trim() === '' ? null : noteHeld(note);
  const actions = (command: NonNullable<typeof decide> | undefined, what: string): PrimaryAction[] =>
    command
      ? VERDICTS.filter((v) => d.verdicts.includes(v) && (!reviewing || v in REVIEW_WORDS)).map((verdict) => ({
          label: (reviewing && REVIEW_WORDS[verdict]) || VERDICT_WORDS[verdict],
          ariaLabel: `${(reviewing && REVIEW_WORDS[verdict]) || VERDICT_WORDS[verdict]}: ${what}`,
          kind: verdict === 'approve' ? 'primary' : verdict === 'reject' ? 'reject' : 'secondary',
          // 7 Dec 2026: the pressed button's loader is the only feedback; no waiting words under the buttons
          reason: command.disabledReason ?? send.lockedReason(command.id) ?? noteReason,
          busy: send.pending === command.id,
          busyLabel: 'Saving…',
          disabled: send.busy,
          onClick: () => void press(command, verdict),
        }))
      : [];
  const command = station === 'approvals' ? decide : review;
  const what = station === 'approvals' ? `${turn?.role ?? ''} approval` : 'SOW review';
  const [first, ...rest] = actions(station === 'approvals' && turn ? decide : station === 'review' && !decide ? review : undefined, what);
  const sow = reads.sow;
  const f = reads.figures?.figures_visible ? reads.figures.standard : null;
  const price = f?.price_before ?? sow?.total ?? null;
  // 7 Dec 2026 (STATION-f-price): the price level the PM chose on the split; approvers see it beside the price
  const level = f?.price_level ?? sow?.split?.price_level ?? 'standard';
  const split = sow?.split ? sow.split.billing_stages.map((s) => s.percent).join(' / ') : sow ? 'Not proposed' : 'Unknown';
  const weeks = sow?.estimates?.indicative_weeks;
  const pdf = station === 'review' && d.document_version_id !== null ? `/api/v1/work/${ctx.workId}/sow/pdf` : null;
  const pdfLink = pdf && (
    <a className={buttonClass('secondary')} href={pdf} download>
      Download PDF
    </a>
  );
  const tolaAll = sow?.overview?.drafted_by_agent === true;
  const sections = sow ? sowSections(sow, null, true) : [];
  const waiting = d.approvals.find((row) => row.status === 'waiting');
  const approvedSoFar = d.approvals.filter((row) => row.status === 'approved');
  const nextAfter = turn ? d.approvals[d.approvals.indexOf(turn) + 1] : undefined;
  const noteAsked = asked && note.trim() === '' ? noteHeld(note) : null;
  const problemLine = send.notice?.kind === 'error' ? `${send.notice.text}${send.notice.detail ? ` ${send.notice.detail}` : ''}` : noteAsked;
  const noteField = command && (first || rest.length > 0) && (
    <TextArea label={reviewing ? 'Notes, needed only if you return it' : 'Note, needed only if you return or refuse it'} limit={NOTE_LIMIT} value={note} onChange={(e) => { setNote(e.target.value); setAsked(false); }} />
  );

  return (
    <ReceiptProblem.Provider value={problemLine}>
    <div id={stationFormId('approvals')}>
      {station === 'approvals' ? (
        <StationLayout
          label="Your decision"
          title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />What you are approving · read only</span>}
          badge={approvedSoFar.length > 0 && <Tag tone="done">{`${approvedSoFar.map((r) => r.role).join(' AND ').toUpperCase()} ${approvedSoFar.length === 1 ? 'HAS' : 'HAVE'} APPROVED`}</Tag>}
          work={
            <>
              <div className="sl-colhead sl-colhead--3">
                <span>What</span>
                <span>Detail</span>
                <span>Value</span>
              </div>
              <ul className="sl-rows sl-rows--table" aria-label="What is being approved">
                <li className="sl-row sl-what"><strong>Price</strong><span>{LEVEL_NAMES[level]}{f?.bands ? ` · +${Number(f.bands[level])}%` : ''}<br /><small>What the client is quoted.</small></span><strong className="sl-what__value">{naira(amountOf(price))}</strong></li>
                <li className="sl-row sl-what"><strong>Billing split</strong><span>{sow?.split ? sow.split.billing_stages.map((s) => <span key={s.name} className="sl-what__line">{`${s.name} · ${s.percent}%`}</span>) : sow ? 'Not proposed' : 'Not read yet'}</span><strong className="sl-what__value">{split}</strong></li>
                {f?.project_cost && <li className="sl-row sl-what"><strong>Total cost</strong><span>{f.breakdown ? `Team ${naira(amountOf(f.breakdown.resource_cost))} · running ${naira(amountOf(f.breakdown.operational_cost))} · contingency ${naira(amountOf(f.breakdown.contingency))}` : ''}<br /><small>Internal. Never reaches the client.</small></span><strong className="sl-what__value">{naira(amountOf(f.project_cost))}</strong></li>}
                {f?.margin_percent && price && f.project_cost && <li className="sl-row sl-what"><strong>Margin</strong><span>{`${Number(f.margin_percent)}% on cost`}</span><strong className="sl-what__value">{naira(Math.round(((amountOf(price) ?? 0) - (amountOf(f.project_cost) ?? 0)) * 100) / 100)}</strong></li>}
                {weeks ? <li className="sl-row sl-what"><strong>Length</strong><span>Indicative; planning sets real dates.</span><strong className="sl-what__value">{`≈ ${weeks} weeks`}</strong></li> : null}
              </ul>
            </>
          }
          receipt={
            <Receipt title={`Approvals${turn ? ` · ${turn.role} · your turn` : ''}`} reference={<ReferenceRow keys={['estimate', 'rule']} />} action={first} more={rest} note={command ? 'Records your name and the time. Return and Refuse need your reason in the note.' : undefined}>
              {turn && <p className="sl-banner">{`Your approval is needed.${nextAfter ? ` Next after you: ${nextAfter.role}.` : ''}`}</p>}
              {!turn && waiting && <p className="sl-banner sl-banner--quiet">{`Waiting for ${roleWords(waiting.role)} to approve the price and billing split.`}</p>}
              <ol className="sl-chain" aria-label="Approvals in turn">
                {d.approvals.map((row, n) => (
                  <li key={row.role} className={row.can_decide ? 'sl-chain__row sl-chain__row--you' : 'sl-chain__row'}>
                    <span className={row.status === 'approved' ? 'sl-chain__dot sl-chain__dot--done' : 'sl-chain__dot'} aria-hidden="true">{row.status === 'approved' ? <Icon name="check" /> : n + 1}</span>
                    <span>
                      <strong>{row.role}</strong>
                      <br />
                      <small>{approvalLine(row, d.approvals)}</small>
                    </span>
                  </li>
                ))}
              </ol>
              {noteField}
            </Receipt>
          }
        />
      ) : (
        <StationLayout
          label="Review the SOW"
          title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{phone ? 'Tola’s SOW. Tap a section to read it.' : 'Tola’s SOW draft · open any section'}</span>}
          badge={<Tag tone="person">{`${sections.length || 12} SECTIONS · ${secOpen.length} OPEN`}</Tag>}
          work={
            <>
              <div className="sl-colhead">
                <span>Sections in PSL’s SOW layout</span>
                <span>{tolaAll ? 'Tola drafted all' : 'Tola drafted the layout'}</span>
              </div>
              {sow ? <SowSectionList sections={sections} open={secOpen} onToggle={(n) => setSecOpen(toggled(secOpen, n))} /> : <p className="wr-hint">Reading the SOW…</p>}
            </>
          }
          receipt={
            <Receipt
              title={`SOW review · ${turn || first ? 'PMO Lead · your turn' : 'PMO Lead'}`}
              lead={
                <div className="sl-receipt__row">
                  <span className="sl-label">What the client will see</span>
                  {pdfLink}
                </div>
              }
              lines={[
                { key: 'price', label: 'Price', value: sow?.total ?? 'Unknown' },
                { key: 'billing', label: 'Billing', value: split },
                { key: 'len', label: 'Length', value: weeks ? `≈ ${weeks} weeks` : 'Not entered' },
              ]}
              action={first}
              more={rest}
              reference={<ReferenceRow keys={['bid', 'rule', 'approvals']} />}
              note={phone ? 'Records your name and the time. Returning asks for notes.' : 'Records your name and the time. Approving lets the client receive it to sign.'}
            >
              <div>
                <p className="sl-label">Prepared by</p>
                <p className="sl-receipt__note">{sow ? (sow.prepared_by ?? 'Not recorded yet') : 'Not read yet'}</p>
              </div>
              <p className="sl-state sl-state--done">✓ Internal figures (cost, contingency, margin) never reach the client</p>
              {noteField}
            </Receipt>
          }
        />
      )}
    </div>
    </ReceiptProblem.Provider>
  );
}

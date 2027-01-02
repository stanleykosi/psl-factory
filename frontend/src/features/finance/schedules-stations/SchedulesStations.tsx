'use client';

// 14 Dec 2026 (FL5 Schedules boards 1 to 3): the schedules line's work page, one station on screen at a time. Inventory: Chidi has read the
// workbook and listed its schedules (what each feeds, who owns it, what it still needs); the person picks owners, decides how monthly
// performance reporting is handled and saves the inventory. Ask the owners: Chidi has drafted a request for each owner; the person edits and
// sends them: each owner gets an in-app alert and the page shows the delivery receipt. Waiting for evidence: who was asked, when it was
// alerted and opened, what each owner sent back (an owner answers on the request, which the waiting station picks up); remind. Review and
// Verified read the existing schedule review. The rules and acceptance checks read "PSL to confirm".
import Link from 'next/link';
import { useMemo, useState } from 'react';

import { Button, Checkbox, Select, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { IncomeSchedulesActions } from '@/features/workspace/IncomeSchedulesActions';
import { HOLD_TEXT, offeredVerdicts, VERDICTS } from '@/features/workspace/incomeSchedulesAdapter';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { buildAction, Chain, chidi, Fact, Foot, Handover, NOTE_LIMIT, plain, plural, PSL_TO_CONFIRM, ToConfirm, UNKNOWN, when, type ChainRow } from '../line-stations/common';
import { MappingView } from '../reports/MappingView';
import { checkSentence, comparedWith, differenceWords, IncomeCheck, IncomeLines, namedHold, NO_LONGER_COUNTS, rowNames, totalLines } from './IncomeSchedule';
import { scheduleReview, type ScheduleReview, CONFIRM_MAPS, CORRECT, MONTHLY, RECORD_IDS, REDRAW, REMIND, REPLY, REVIEW, SAVE, SEND, STATIONS, stationOf, type Readback, type SchedStation } from './model';

const IDS = [...RECORD_IDS, REPLY, REVIEW, CONFIRM_MAPS, CORRECT, REDRAW];
const REQUEST_LIMIT = 1000;
const lines = (...rows: [string, React.ReactNode, React.ReactNode?][]): ReceiptLine[] => rows.map(([label, value, sub]) => ({ key: label, label, value, sub }));

export function SchedulesStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const st = r.st;
  const station: SchedStation = STATIONS.find((s) => s === viewed) ?? stationOf(st);
  const [pressed, setPressed] = useState('');
  const byId = (id: string) => commands.find((c) => c.id === id);
  // whether the last press counted accounts as ₦0, for the words said afterwards
  const [counted, setCounted] = useState(false);
  useToastWhen(send.notice?.kind === 'success' ? (send.notice.commandId === CONFIRM_MAPS ? (counted ? 'Counted as ₦0 and confirmed.' : 'Account maps confirmed.') : send.notice.commandId === REDRAW ? 'The mapping is up to date. Check it, then confirm it.' : 'Recorded.') : null);
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const problem = notice ? [notice.text, notice.detail].filter(Boolean).join(' ') : null;

  // the owners the person picked and the monthly-performance choice start from what was saved, else from the workbook
  const saved = useMemo(() => Object.fromEntries(st.schedules.filter((s) => s.owner_id !== null).map((s) => [s.key, String(s.owner_id)])), [st.schedules]);
  const [owners, setOwners] = useState<Record<string, string>>({});
  const [monthly, setMonthly] = useState<string | null>(null);
  const ownerOf = (key: string) => owners[key] ?? saved[key] ?? '';
  const monthlyNow = monthly ?? st.monthly_performance.recorded ?? (st.monthly_performance.policy === 'undecided' ? null : st.monthly_performance.policy);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [remind, setRemind] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});

  const income = st.kind === 'income';
  const period = st.header.period ? ` for ${st.header.period}` : '';
  const records = useReference([
    income
      ? { key: 'workbook', label: 'Where it came from', body: <p className="st-line">{st.drawn_from_books ? `Drawn from QuickBooks${period}.` : `The supplied income detail${period}.`}</p> }
      : { key: 'workbook', label: 'The workbook', body: <p className="st-line">{st.workbook ?? 'No workbook is attached.'}{st.coverage ? ` · Coverage: ${st.coverage.replaceAll('_', ' ')}.` : ''}</p> },
    { key: 'rules', label: 'Schedule rules', body: <p className="st-line">{st.rules === 'confirmed' ? `The ${income ? 'income' : 'inventory'} rules are set in Setup.` : `The ${income ? 'income' : 'inventory'} rules and acceptance checks are ${PSL_TO_CONFIRM}.`}</p> },
  ]);
  const act = (id: string, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction | undefined => {
    const c = byId(id);
    return c ? buildAction(send, IDS, pressed, setPressed, c, label, kind, held, onClick) : undefined;
  };
  const toConfirm = st.rules === 'confirmed' ? [] : [{ what: 'Schedule rules and acceptance checks', state: 'Not confirmed. They block only the review step.' }];
  const unowned = st.schedules.filter((s) => ownerOf(s.key) === '' && !s.restricted).length;
  const asked = st.schedules.filter((s) => s.request !== null);
  const common = { st, phone, reference: records.links, toConfirm };

  const chain = (mark: ChainRow['mark'], text: string): ChainRow[] => [
    { key: 'prep', mark: st.inventory ? 'done' : 'you', who: <>Inventory{st.inventory ? ` · ${st.inventory.by}` : ''}</>, what: st.inventory ? when(st.inventory.at) : 'Your turn' },
    { key: 'ask', mark: st.requests ? 'done' : mark, who: 'Ask the owners', what: st.requests ? `Sent · ${when(st.requests.at)}` : text },
    { key: 'rev', mark: 'next', who: <>Review{st.reviewers.length > 0 ? ` · ${st.reviewers.join(', ')}` : ''}</>, what: 'When the evidence is in' },
  ];

  return (
    <ReceiptProblem.Provider value={problem}>
      <div className="wr-actions fls">
        {st.kind === 'income' && !['review', 'verify', 'export'].includes(station) && (
          <IncomeStation st={st} phone={phone} reference={records.links} toConfirm={toConfirm} send={send} confirmMaps={byId(CONFIRM_MAPS)} redraw={byId(REDRAW)} correct={byId(CORRECT)} scope={ctx.caseId} onPress={setCounted} actions={r.schedule ? <IncomeSchedulesActions readback={r.schedule} ctx={ctx} commands={commands} reload={reload} onAccessLost={onAccessLost} names={rowNames(st)} reviewForm={false} /> : null} />
        )}
        {st.kind === 'inventory' && station === 'inventory' && (
          <StationLayout
            id="station-inventory"
            label="Inventory"
            title={chidi(phone ? 'Chidi’s schedule inventory' : 'Chidi’s schedule inventory · change anything', !st.investigated)}
            badge={<Tag tone={st.investigated ? 'neutral' : 'agent'} pulse={!st.investigated}>{st.investigated ? 'Draft' : 'WORKING'}</Tag>}
            work={
              !st.investigated ? (
                <Foot>Chidi is reading the workbook and listing its schedules. Nothing is needed from you until it has finished.</Foot>
              ) : (
                <>
                  <Handover lead={`${st.header.preparer ?? 'The preparer'}, here are the ${plural(st.schedules.length, 'schedule', 'schedules')} in the workbook.`}>
                    Chidi read the workbook and listed what each one feeds, who owns it and what it still needs. Choose an owner for each, make the one decision below, then save the inventory.
                  </Handover>
                  <ColHead title="Schedules" note={`${st.schedules.length} · from the workbook`} />
                  {st.schedules.map((s) => (
                    <FieldRow key={s.key} label={s.key} agent="Chidi" whyHeading="why this is on the list." why={s.restricted ? 'You can’t see the details of this schedule.' : `${s.purpose}${s.feeds.length > 0 ? ` It feeds ${s.feeds.join(', ')}.` : ' Nothing in the workbook says what it feeds.'}${s.needs.length > 0 ? ` Still needs: ${s.needs.join('; ')}.` : ''}`}>
                      <RowText label={`${s.key}, what it feeds`}>
                        <strong>{s.restricted ? 'Restricted' : s.feeds.length > 0 ? `Feeds ${s.feeds.join(', ')}` : 'Feeds: not stated'}</strong>
                        {s.needs.length > 0 && <span className="fls-aside"> · Still needs: {s.needs.join(', ')}</span>}
                      </RowText>
                      {!s.restricted && (
                        <Select
                          label={`Owner of ${s.key}`}
                          placeholder="Choose an owner"
                          options={st.people.map((p) => ({ value: String(p.id), label: p.name }))}
                          value={ownerOf(s.key) || undefined}
                          onChange={(v) => setOwners({ ...owners, [s.key]: v })}
                          disabled={!st.can_record}
                        />
                      )}
                    </FieldRow>
                  ))}
                  <ColHead title="One decision" note="Yours" />
                  <FieldRow label="Monthly performance reporting" agent="Chidi" whyHeading="why I’m asking." why="The workbook is silent on whether monthly performance reporting is part of these schedules or reported separately. Chidi won’t guess.">
                    <ChoiceGroup label="Monthly performance reporting" choices={MONTHLY} value={monthlyNow} onChange={setMonthly} readOnly={!st.can_record} />
                    {monthlyNow === null && <span className="st-note">{PSL_TO_CONFIRM}</span>}
                  </FieldRow>
                  <Foot>Chidi lists and drafts. Who owns a schedule and how monthly performance is reported are yours to decide.</Foot>
                </>
              )
            }
            receipt={
              <Receipt
                title="Inventory · updates as you change"
                lines={lines(['Schedules', st.schedules.length], ['With an owner', `${st.schedules.filter((s) => ownerOf(s.key) !== '').length} of ${st.schedules.length}`, unowned > 0 ? `${plural(unowned, 'still needs one', 'still need one')}` : undefined], ['Monthly performance', MONTHLY.find((m) => m.value === monthlyNow)?.label ?? 'Not decided'])}
                card={phone}
                action={act(SAVE, 'Save the inventory', 'primary', st.investigated ? null : 'Chidi has not finished reading the workbook.', () => void send.run(byId(SAVE)!, { payload: { owners: Object.fromEntries(Object.entries({ ...saved, ...owners }).filter(([, v]) => v !== '')), monthly_performance: monthlyNow } }))}
                note={st.inventory ? `Saved by ${st.inventory.by} on ${when(st.inventory.at)}.` : 'Records you, the owners you chose and the time. Next: Chidi drafts a request for each owner.'}
                reference={records.links}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {st.kind === 'inventory' && station === 'ask' && (
          <StationLayout
            id="station-ask"
            label="Ask the owners"
            title={chidi(phone ? 'Chidi’s requests' : 'Chidi’s requests · edit before they go', false)}
            badge={<Tag tone={st.requests ? 'done' : 'neutral'}>{st.requests ? 'SENT' : 'Draft'}</Tag>}
            work={
              <>
                <Handover lead="Chidi drafted a request for each owner.">Edit the words if you like. Nothing is sent until you press the button.</Handover>
                {st.schedules.filter((s) => ownerOf(s.key) !== '' && !s.restricted).map((s) => {
                  const text = drafts[s.key] ?? s.request ?? `Please send the evidence for ${s.key}${s.needs.length > 0 ? `: ${s.needs.join(', ').toLowerCase()}` : ''}.`;
                  return (
                    <FieldRow key={s.key} label={s.key} agent="Chidi" whyHeading="why this is asked." why={s.needs.length > 0 ? `${s.key} still needs: ${s.needs.join('; ')}.` : `${s.key} has nothing listed as missing.`}>
                      <TextArea label={`Request to ${s.owner ?? 'the owner'} for ${s.key}`} limit={REQUEST_LIMIT} value={text} onChange={(e) => setDrafts({ ...drafts, [s.key]: e.target.value })} disabled={st.requests !== null || !st.can_record} />
                      <span className="fls-aside">{s.owner ?? UNKNOWN}</span>
                    </FieldRow>
                  );
                })}
                {st.requests && asked.some((s) => s.delivery) && (
                  <>
                    <ColHead title="Alerts sent" note="Each owner got an internal message" />
                    {asked.map((s) => (
                      <FieldRow key={s.key} label={s.key} bare>
                        <RowText label={`${s.key}, delivery receipt`}>
                          <strong>{s.delivery ? `Alert sent to ${s.delivery.to}` : 'No alert sent'}</strong>{' '}
                          <span className="fls-aside">{s.delivery ? `${when(s.delivery.at)} · ${s.delivery.seen_at ? `Opened ${when(s.delivery.seen_at)}` : 'Not opened yet'}` : ''}</span>
                        </RowText>
                      </FieldRow>
                    ))}
                  </>
                )}
                <Foot>Chidi drafts; you decide what is asked. Nothing is sent until you press the button. Each owner gets an internal message with the words you see here.</Foot>
              </>
            }
            receipt={
              <Receipt
                title="Requests · updates as you change"
                lines={lines(['Requests', st.schedules.filter((s) => ownerOf(s.key) !== '' && !s.restricted).length], ['Owners', new Set(st.schedules.map((s) => ownerOf(s.key)).filter(Boolean)).size])}
                card={phone}
                action={st.requests && !st.schedules.some((s) => ownerOf(s.key) !== '' && !s.restricted && !s.delivery) ? undefined : act(SEND, `Send the ${plural(st.schedules.filter((s) => ownerOf(s.key) !== '' && !s.restricted && !s.delivery).length, 'request', 'requests')}`, 'primary', st.inventory ? null : 'Save the inventory first.', () => void send.run(byId(SEND)!, { payload: { requests: st.schedules.filter((s) => ownerOf(s.key) !== '' && !s.restricted).map((s) => ({ schedule: s.key, text: (drafts[s.key] ?? s.request ?? `Please send the evidence for ${s.key}${s.needs.length > 0 ? `: ${s.needs.join(', ').toLowerCase()}` : ''}.`).trim() })) } }))}
                note={st.requests && !st.schedules.some((s) => ownerOf(s.key) !== '' && !s.restricted && !s.delivery) ? `Sent by ${st.requests.by} on ${when(st.requests.at)}.` : 'Records you and the time. Sends each owner an internal message with the words you see here. Nothing is added to the accounts.'}
                reference={records.links}
              >
                <Chain rows={chain('you', 'Your turn')} />
              </Receipt>
            }
          />
        )}
        {st.kind === 'inventory' && station === 'wait' && (
          <StationLayout
            id="station-wait"
            label="Waiting for evidence"
            title={plain('Waiting for the owners’ evidence')}
            badge={<Tag tone="waiting">WAITING</Tag>}
            work={
              <>
                <Handover lead={`${plural(asked.length, 'request', 'requests')} sent.`}>An owner answers on the request; what they send comes back here. Chidi does not judge it: you read each answer.</Handover>
                {st.mine.some((m) => !m.answered) && (
                  <>
                    <ColHead title="Asked of you" note="Answer on the request" />
                    {st.mine.filter((m) => !m.answered).map((m) => (
                      <FieldRow key={m.schedule} label={m.schedule} bare>
                        <RowText label={`${m.schedule}, the request`}>
                          <span className="fls-aside">{m.text}</span>
                        </RowText>
                        <TextArea label={`Your answer for ${m.schedule}`} limit={REQUEST_LIMIT * 4} value={answers[m.schedule] ?? ''} onChange={(e) => setAnswers({ ...answers, [m.schedule]: e.target.value })} />
                        {(() => {
                          const c = byId(REPLY);
                          const held = (answers[m.schedule] ?? '').trim() === '' ? 'Write your answer first.' : null;
                          const a = c ? act(REPLY, 'Send the evidence', 'primary', held, () => void send.run(c, { schedule: m.schedule, note: (answers[m.schedule] ?? '').trim() }).then((o) => o === 'sent' && setAnswers({ ...answers, [m.schedule]: '' }))) : undefined;
                          return a ? (
                            <>
                              <Button kind="primary" disabled={!!a.reason || a.disabled} onClick={a.onClick}>{a.label}</Button>
                              {a.reason && <span className="fls-aside">{a.reason}</span>}
                            </>
                          ) : null;
                        })()}
                      </FieldRow>
                    ))}
                  </>
                )}
                <ColHead title="What has come back" note={st.requests ? when(st.requests.at) : ''} />
                {asked.map((s) => (
                  <FieldRow key={s.key} label={s.key} bare>
                    <RowText label={`${s.key}, request`}>
                      <strong>{s.owner ?? UNKNOWN}</strong> <span className="fls-aside">{s.reply ? 'Received' : 'Nothing yet'}</span>
                      <span className="fls-aside"> · {s.request}</span>
                      {s.delivery && <span className="fls-aside"> · Alert sent {when(s.delivery.at)}, {s.delivery.seen_at ? `opened ${when(s.delivery.seen_at)}` : 'not opened yet'}{s.delivery.reminders > 0 ? `, reminded ${plural(s.delivery.reminders, 'time', 'times')}` : ''}</span>}
                      {s.reply && <span className="fls-aside"> · “{s.reply.note}” {s.reply.by}, {when(s.reply.at)}</span>}
                    </RowText>
                    {!s.reply && (
                      <Checkbox label="Remind" checked={remind.includes(s.key)} onChange={(e) => setRemind(e.target.checked ? [...remind, s.key] : remind.filter((k) => k !== s.key))} disabled={!st.can_record} />
                    )}
                    {s.reminded && !s.reply && <Tag tone="waiting">Reminded</Tag>}
                  </FieldRow>
                ))}
                {asked.length === 0 && <Fact lead={<strong>Nothing sent yet</strong>} />}
              </>
            }
            receipt={
              <Receipt
                title="Waiting · updates as evidence arrives"
                lines={lines(['Asked', asked.length], ['Received', st.replies], ['Nothing yet', asked.filter((s) => !s.reply).length], ['Reminded', asked.filter((s) => s.reminded && !s.reply).length])}
                card={phone}
                action={act(REMIND, remind.length > 0 ? `Remind ${plural(remind.length, 'owner', 'owners')}` : 'Remind', 'secondary', remind.length > 0 ? null : 'Tick the owners to remind.', () => void send.run(byId(REMIND)!, { payload: { schedules: remind } }).then((o) => o === 'sent' && setRemind([])))}
                note="Records you and the time. Sends an internal reminder to the owners with nothing back. Nothing is added to the accounts."
                reference={records.links}
              >
                <ToConfirm items={toConfirm} />
              </Receipt>
            }
          />
        )}
        {(station === 'review' || station === 'verify' || station === 'export') && <ReviewStation {...common} r={r} station={station} act={act} send={send} byId={byId} />}
        {records.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Send = ReturnType<typeof useWorkCommand>;

/** The income schedule: why it is held in plain words, its rows, and the writes the schedule page offers (settle duplicates, correct a returned row). */
function IncomeStation({ st, phone, reference, toConfirm, actions, send, confirmMaps, redraw, correct, scope, onPress }: { st: Readback['st']; phone: boolean; reference: React.ReactNode; toConfirm: { what: string; state: string }[]; actions: React.ReactNode; send: Send; confirmMaps: LineActionsProps<Readback>['commands'][number] | undefined; redraw: LineActionsProps<Readback>['commands'][number] | undefined; correct: LineActionsProps<Readback>['commands'][number] | undefined; scope: string; onPress: (counting: boolean) => void }) {
  // the accounts one press counts as ₦0 are named with that press, so they are not listed a second time as held
  const counting = st.confirm?.accounts ?? [];
  const holds = st.holds.length + st.fixes.length + (st.confirm ? 1 : 0); // waiting for Finance to confirm the maps is a hold too
  const held = holds > 0;
  const others = st.accounts;
  const othersTotal = st.accounts_total;
  // once the line has moved past preparing, these two stations only show what was prepared
  if (['output_review', 'withdrawn', 'complete'].includes(st.stage)) {
    return (
      <StationLayout
        id="station-income"
        label="Schedule"
        title={plain(st.header.period ? `The ${st.header.period} income schedule` : 'The income schedule')}
        badge={<Tag tone="done">DONE</Tag>}
        work={<IncomeLines st={st} />}
        receipt={<Receipt title="The income schedule" lines={lines(['Income lines', st.income?.count ?? st.schedules.length], ...totalLines(st), ['Difference', differenceWords(st)])} card={phone} reference={reference} />}
      />
    );
  }
  return (
    <StationLayout
      id="station-income"
      label="Schedule"
      title={plain('The income schedule')}
      badge={<Tag tone={held ? 'waiting' : 'neutral'}>{held ? 'HELD' : 'IN PROGRESS'}</Tag>}
      work={
        <>
          {st.fixes.map((f) => (
            <Fact key={f.text} tone="held" lead={<strong>{f.text}</strong>} mark="!">
              <Link href={f.url} className="psl-link">{f.where}</Link>
            </Fact>
          ))}
          {correct && (
            <Button busy={send.pending === correct.id} disabled={send.busy} reason={send.lockedReason(correct.id) ?? undefined} onClick={() => void send.run(correct)}>{correct.label}</Button>
          )}
          {st.confirm && (
            <>
              <Fact tone="held" lead={<strong>{st.confirm.said ?? (counting.length ? nothingPosted(counting.length) : 'The account maps are waiting for Finance to confirm them.')}</strong>} mark="!" />
              {counting.map((name, i) => (
                <FieldRow key={`${name}-${i}`} label={name} bare>
                  <RowText label={name}>
                    <strong>{name}</strong>
                    <span className="fls-aside"> · {st.no_postings_words}</span>
                  </RowText>
                </FieldRow>
              ))}
              <div className="fls-maps">
                {redraw ? (
                  <Button kind="primary" busy={send.pending === redraw.id} busyLabel="Drawing…" disabled={send.busy} reason={send.lockedReason(redraw.id) ?? undefined} onClick={() => void send.run(redraw)}>{redraw.label}</Button>
                ) : confirmMaps ? (
                  <MapConfirmation key={JSON.stringify(confirmMaps.tokens)} scope={scope} st={st} send={send} command={confirmMaps} onPress={onPress} />
                ) : (
                  <span className="fls-aside">
                    {st.confirm.why ?? 'Reload to obtain the current mapping before confirming.'}
                    {st.confirm.where && <> <Link href={st.confirm.where.url} className="psl-link">{st.confirm.where.label}</Link></>}
                  </span>
                )}
              </div>
            </>
          )}
          {others.length > 0 && (
            <>
              <ColHead title="Accounts held" note={`${others.length}${othersTotal > others.length ? ` of ${othersTotal}` : ''} · not counted as zero`} />
              {others.map((a, index) => (
                <Fact key={`${a.account}-${index}`} tone="held" lead={<strong>{a.account}</strong>} mark="!">
                  <span className="fls-aside">{a.why} </span>
                  <Link href={a.url} className="psl-link">{a.where}</Link>
                </Fact>
              ))}
            </>
          )}
          {/* a reason about one line is said under that line, not here as well */}
          {[...new Set(st.holds.filter((h) => !st.schedules.some((s) => s.needs.includes(h))).map((h) => namedHold(h, rowNames(st))))].map((h) => (
            <Fact key={h} tone="held" lead={<strong>{h}</strong>} mark="!" />
          ))}
          {st.no_postings.length > 0 && (
            <>
              <ColHead title="Counted as ₦0" note={`${st.no_postings.length}${st.no_postings_total > st.no_postings.length ? ` of ${st.no_postings_total}` : ''}`} />
              {st.no_postings.map((a, index) => (
                <FieldRow key={`${a.account}-${index}`} label={a.account} bare>
                  <RowText label={a.account}>
                    <strong>{a.account}</strong>
                    <span className="fls-aside"> · ₦0 · {st.no_postings_words}</span>
                  </RowText>
                </FieldRow>
              ))}
            </>
          )}
          <IncomeLines st={st} />
          {actions}
        </>
      }
      receipt={
        <Receipt title="The income schedule" lines={lines(['Income lines', st.income?.count ?? st.schedules.length], ['Held for', holds === 0 ? 'Nothing' : plural(holds, 'reason', 'reasons')])} card={phone} note="Nothing is added to the accounts from this page." reference={reference}>
          <ToConfirm items={toConfirm} />
        </Receipt>
      }
    />
  );
}

/** The review, the verified state and the export. The decision (evidence and a note for every verdict) is drawn on the review only, and
 *  after an approval only behind "Withdraw this approval". VERIFIED and "Approved" come from the record, never from the station on screen. */
function ReviewStation({ st, phone, reference, toConfirm, r, station, act, send, byId }: { st: Readback['st']; phone: boolean; reference: React.ReactNode; toConfirm: { what: string; state: string }[]; r: Readback; station: SchedStation; act: (id: string, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void) => PrimaryAction | undefined; send: Send; byId: (id: string) => LineActionsProps<Readback>['commands'][number] | undefined }) {
  const [evidence, setEvidence] = useState('');
  const [note, setNote] = useState('');
  const [withdrawing, setWithdrawing] = useState(false);
  const sch = r.schedule;
  const verdicts = sch && station === 'review' ? offeredVerdicts(sch) : [];
  const command = byId(REVIEW);
  const correct = byId(CORRECT);
  const proof = sch?.evidence.filter((e) => e.kind === 'finance_review') ?? [];
  const chosen = proof.find((e) => String(e.id) === evidence);
  const held = chosen ? (note.trim() === '' ? 'Add a note.' : note.length > NOTE_LIMIT ? `The note is over ${NOTE_LIMIT} characters.` : null) : 'Choose the evidence this decision rests on.';
  const mine = verdicts.length > 0 && command !== undefined;
  const revoking = mine && verdicts.includes('revoke');
  const showForm = mine && (!revoking || withdrawing);
  const buttons = showForm
    ? VERDICTS.filter(([v]) => verdicts.includes(v))
        .map(([v, label]) => act(REVIEW, label, v === 'approve' ? 'primary' : v === 'reject' ? 'reject' : 'secondary', held, () => chosen && void send.run(command, { verdict: v, evidence_id: chosen.id, note: note.trim() }).then((o) => o === 'sent' && (setNote(''), setEvidence(''), setWithdrawing(false)))))
        .filter((a): a is PrimaryAction => !!a)
    : [];

  const income = st.kind === 'income';
  const state = st.check?.state ?? 'not_reviewed';
  const verified = state === 'checked';
  const decision = st.decision;
  const voided = decision?.verdict === 'approve' && state === 'changed' && st.stage !== 'complete';
  const approved = decision?.verdict === 'approve' && !voided;
  const returned = decision?.verdict === 'return' || decision?.verdict === 'reject';
  const early = income && !decision && !mine && !['output_review', 'withdrawn', 'complete'].includes(st.stage);
  const books = comparedWith(st);
  const words = decision ? `${decision.by}, ${when(decision.at)}` : '';
  const said = voided ? NO_LONGER_COUNTS
    : approved ? `Approved by ${words}.`
    : decision?.verdict === 'revoke' ? `${decision.by} withdrew the approval on ${when(decision.at)}.${mine ? ' Approve it again, or leave it withdrawn.' : ''}`
    : returned ? `${decision?.verdict === 'reject' ? 'Rejected' : 'Returned'} by ${words}.`
    : null;

  const chain: ChainRow[] = [
    income
      ? { key: 'prep', mark: early ? 'next' : 'done', who: <>Prepared{st.header.preparer ? ` · ${st.header.preparer}` : ''}</>, what: early ? 'Not ready yet' : st.drawn_from_books ? 'Chidi drew it from QuickBooks' : 'Ready for review' }
      : { key: 'inv', mark: 'done', who: <>Inventory{st.inventory ? ` · ${st.inventory.by}` : ''}</>, what: st.inventory ? when(st.inventory.at) : '' },
    { key: 'rev', mark: approved ? 'done' : mine && !revoking ? 'you' : 'next', who: <>Review{st.reviewers.length > 0 ? ` · ${st.reviewers.join(', ')}` : ''}</>, what: approved ? 'Approved' : voided ? 'No longer counts' : returned ? 'Sent back' : decision?.verdict === 'revoke' ? 'Approval withdrawn' : mine ? 'Your review is needed' : 'Waiting for the reviewer' },
    ...(income ? [{ key: 'check', mark: verified ? 'done' : 'next', who: 'Final check · the factory', what: verified ? 'Checked' : state === 'checking' ? 'Checking' : state === 'not_running' ? 'Not running' : state === 'changed' ? 'Records changed' : 'After the review' } satisfies ChainRow] : []),
  ];

  const title = station === 'review' ? `What you are reviewing · ${income ? 'income schedule' : 'the schedule inventory'}`
    : station === 'export' ? 'Export'
    : income ? (state === 'checking' ? 'The factory is checking the result' : `The ${st.header.period ? `${st.header.period} ` : ''}income schedule${verified ? ' · verified' : ''}`)
    : `The schedule inventory${verified ? ' · verified' : ''}`;

  const decide = showForm && (
    <section className="fls-decide" aria-label="Your decision">
      <h4 className="wr-sub">Your decision</h4>
      <Select label="Evidence for this decision" placeholder="Choose the evidence" options={proof.map((e) => ({ value: String(e.id), label: e.label }))} value={evidence || undefined} onChange={setEvidence} />
      <TextArea label="Note" limit={NOTE_LIMIT} value={note} onChange={(e) => setNote(e.target.value)} />
      {income && !revoking && <span className="fls-aside">Approving posts nothing to {books}.</span>}
    </section>
  );

  const rows = !income && (
    <>
      <ColHead title="Schedules" note={plural(st.schedules.length, 'schedule', 'schedules')} />
      {st.schedules.map((s) => (
        <FieldRow key={s.key} label={s.key} bare>
          <RowText label={s.key}>
            <strong>{s.owner ?? UNKNOWN}</strong> <span className="fls-aside">{s.needs.length > 0 ? `Still needs: ${s.needs.join(', ')}` : 'Nothing missing'}</span>
          </RowText>
        </FieldRow>
      ))}
    </>
  );

  let work: React.ReactNode;
  if (station === 'export') {
    work = <Fact lead={<strong>{verified ? 'Verified. Exporting is optional and posts nothing.' : 'Optional. The schedule can be exported after it is verified.'}</strong>} />;
  } else if (station === 'verify') {
    const sentence = checkSentence(st);
    work = income ? <IncomeCheck st={st} /> : (
      <>
        {sentence && <Fact lead={<strong>{sentence}</strong>} />}
        {rows}
      </>
    );
  } else {
    work = early ? <Fact lead={<strong>Not ready for review yet. See Prepare the schedule.</strong>} /> : (
      <>
        {said && (
          <Fact tone={voided || returned ? 'held' : undefined} lead={<><strong>{said}</strong>{returned && decision?.note && <span>“{decision.note}”</span>}{returned && <span>Correct it at Prepare the schedule.</span>}</>}>
            {revoking && !withdrawing && <Button kind="link" onClick={() => setWithdrawing(true)}>Withdraw this approval</Button>}
          </Fact>
        )}
        {/* withdrawn and read again since: the schedule can be drawn from the newer records */}
        {st.stage === 'withdrawn' && correct && (
          <div className="fls-maps">
            <Button busy={send.pending === correct.id} disabled={send.busy} reason={send.lockedReason(correct.id) ?? undefined} onClick={() => void send.run(correct)}>{correct.label}</Button>
          </div>
        )}
        {income ? <IncomeLines st={st} /> : rows}
        {decide}
      </>
    );
  }

  return (
    <StationLayout
      id={`station-${station}`}
      label={station === 'review' ? 'Review' : station === 'verify' ? 'Verified' : 'Export'}
      title={plain(title)}
      badge={station === 'review' ? (income ? <Tag tone="neutral">READ ONLY</Tag> : undefined) : verified ? <Tag tone="done">VERIFIED</Tag> : undefined}
      work={
        <>
          {station === 'review' && st.review_hold && <Fact tone="held" lead={<strong>The review is on hold</strong>} mark="!"><span className="fls-aside">{st.review_hold === 'review_rule_missing' || st.review_hold === 'reviewer_missing' ? HOLD_TEXT[st.review_hold] : st.review_hold}</span></Fact>}
          {work}
          {st.rules !== 'confirmed' && <Foot>{PSL_TO_CONFIRM} for the schedule rules and acceptance checks until PSL sets them.</Foot>}
        </>
      }
      receipt={
        <Receipt
          title={`${station === 'review' ? 'Review' : station === 'verify' ? 'Verify' : 'Export'} · ${income ? 'income schedule' : 'the schedule inventory'}`}
          lines={
            station !== 'review' ? undefined
              : income ? (early ? undefined : lines(['Income lines', st.income?.count ?? st.schedules.length], ...totalLines(st), ['Difference', differenceWords(st)]))
              : lines(['Schedules', st.schedules.length], ['Still needing something', st.schedules.filter((s) => s.needs.length > 0).length])
          }
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          note={showForm ? 'Records you and the time.' : station === 'review' && !decision && !early ? 'Only the schedule reviewer decides this.' : undefined}
          reference={reference}
        >
          <ToConfirm items={toConfirm} />
          <Chain rows={chain} />
        </Receipt>
      }
    />
  );
}

const nothingPosted = (n: number) => n === 1 ? '1 account had nothing posted this month, so its amount can be ₦0.' : `${n} accounts had nothing posted this month, so their amounts can be ₦0.`;

function MapConfirmation({ scope, st, send, command, onPress }: {
  scope: string; st: Readback['st']; send: Send; command: LineActionsProps<Readback>['commands'][number]; onPress: (counting: boolean) => void;
}) {
  const [reviewed, setReviewed] = useState<ScheduleReview>();
  const current = scheduleReview(st);
  if (!current) return null;
  const matches = reviewed && JSON.stringify(reviewed) === JSON.stringify(current);
  return <>
    <MappingView scope={scope} period={null} mapping={current} onReviewed={() => setReviewed(current)} />
    <Button kind="primary" busy={send.busy} busyLabel="Confirming…" disabled={!matches || !!send.lockedReason(command.id)}
      reason={matches ? send.lockedReason(command.id) ?? undefined : 'Open the account mapping first.'}
      onClick={() => { if (matches) { onPress(!!st.confirm?.accounts.length); void send.run(command, { ...reviewed }); } }}>{command.label}</Button>
  </>;
}

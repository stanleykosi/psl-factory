'use client';

// 14 Dec 2026 (FL3 Management accounts boards): the accounts line's work page, one station on screen at a time, from the accounting read and
// the stations read. Line up: Chidi's working state, then the mapping (what lined up and what has no report line, shown "Not matched", never
// 0) and "Send for review" with the person's choice for each open account. Review: the Finance reviewer's take, decide and note. Adjustments,
// Notes, Balance sheet, Budget and Income breakdown are WorkStations. Publish: the Finance Lead's decision, then the factory's sending and
// receipt check. Sending, the press lock and the error words are useWorkCommand's, and a result is told from the re-read. Nothing is posted
// to QuickBooks.
import { useState, type ReactNode } from 'react';

import { AgentChecklist, Button, Callout, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { amountWord, statusWord } from '@/features/accounts-intake/model';
import { decideHeld, decideInputs, NOTE_MAX, PUBLISH_IDS, PUBLISH_TEXT, accountingBoard, jobRows } from '@/features/accounts-intake/publishModel';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { usePersonName } from '../who';
import { IDS } from './commands';
import { STATIONS, firstTask, lineupSteps, lining, matchOf, NOT_MATCHED, NOT_YET, partsOf, stationOf, VERDICT_WORDS, type Back, type Station } from './model';
import { action, AttachedFile, chidi, Held, NOT_POSTED, type Send } from './parts';
import { SentBack } from './SentBack';
import { Adjustments, Budget, BalanceSheet, IncomeBreakdown, Notes } from './WorkStations';

import '@/features/stations/stations.css';
import './accounts-stations.css';

export function AccountsStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Back>) {
  const viewed = useViewedStation();
  const station: Station = (STATIONS as string[]).includes(viewed ?? '') ? (viewed as Station) : stationOf(r);
  const phone = useIsPhone();
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [note, setNote] = useState('');
  const [chosen, setChosen] = useState('');
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const problem = send.notice?.kind === 'error' ? send.notice.detail ?? send.notice.text : null;
  const references = useReference([
    { key: 'mapping', label: 'Approved mapping', body: <p>{r.mapping ? `${r.mapping.entity} · ${r.mapping.period} · ${r.mapping.currency}` : 'The mapping is not ready yet.'}</p> },
  ]);
  const s = r.stations ?? null;
  const work = s ? { s, commands, send, phone, references: references.links, problem } : null;
  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions ac">
        {station === 'lineup' && <LineUp r={r} commands={commands} send={send} phone={phone} references={references.links} problem={problem} />}
        {station === 'adjustments' && work && <Adjustments {...work} />}
        {station === 'review' && s?.returned && <SentBack r={r} phone={phone} references={references.links} problem={problem} />}
        {station === 'review' && !s?.returned && (
          <Review r={r} commands={commands} send={send} phone={phone} note={note} setNote={setNote} chosen={chosen} setChosen={setChosen} problem={problem} references={references.links} />
        )}
        {station === 'notes' && work && <Notes {...work} />}
        {station === 'balance' && work && <BalanceSheet {...work} />}
        {station === 'budget' && work && <Budget {...work} />}
        {station === 'breakdown' && work && <IncomeBreakdown {...work} />}
        {station === 'verify' && <Publish r={r} commands={commands} send={send} phone={phone} references={references.links} problem={problem} />}
        {station !== 'lineup' && station !== 'review' && station !== 'verify' && !work && <Callout kind="warning">We couldn’t load this station. Reload the page.</Callout>}
        {references.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

function LineUp({ r, commands, send, phone, references, problem }: { r: Back; commands: LineActionsProps<Back>['commands']; send: Send; phone: boolean; references: ReactNode; problem: ReactNode }) {
  const name = usePersonName();
  const w = r.work;
  const s = r.stations ?? null;
  const open = s?.unmatched ?? [];
  const lines0 = s?.report_lines ?? [];
  // the person's choice for each account with no report line: a report line, or left open for the reviewer (the default; never guessed)
  const [picks, setPicks] = useState<Record<string, string | null>>(() => Object.fromEntries((s?.records.lineup?.data.choices ?? []).map((c) => [c.account, c.report_line])));
  // Chidi's suggestion for each account, until the person picks something else; a saved send keeps what was chosen
  const ideas = Object.fromEntries((s?.suggestions ?? []).map((x) => [x.account, x]));
  const choice = (account: string) => (account in picks ? picks[account] : (ideas[account]?.report_line ?? null));
  const command = commands.find((c) => c.id === IDS.send);
  const ask = commands.find((c) => c.id === IDS.ask);
  const wait = lining(r);
  // the stations read is there, the accounts were not sent yet, and this reader may send them
  const editing = s !== null && !s.worked && command !== undefined && !wait;
  const rows = r.mapping?.rows ?? [];
  const m = matchOf(rows);
  const more = r.mapping?.has_more_rows === true;
  const lines: ReceiptLine[] = wait
    ? [
        { key: 'tb', label: 'Trial balance', value: w.source_id !== null ? 'Source accepted' : NOT_YET },
        { key: 'matched', label: 'Matched so far', value: NOT_YET, sub: 'By the approved mapping' },
        { key: 'gaps', label: 'Accounts with no report line', value: NOT_YET, sub: 'Not counted yet' },
      ]
    : [
        { key: 'rows', label: 'Accounts read', value: r.mapping ? `${m.total}${more ? ' or more' : ''}` : NOT_YET },
        { key: 'matched', label: 'Matched by the approved mapping', value: r.mapping ? String(m.matched) : NOT_YET },
        { key: 'gaps', label: 'No report line', value: r.mapping ? `${m.unmatched.length}, shown “${NOT_MATCHED.toLowerCase()}”` : NOT_YET, sub: 'Never shown as 0' },
      ];
  return (
    <StationLayout
      id="station-accounting"
      label="Line up"
      title={chidi(wait ? 'Chidi is lining up the accounts' : editing ? (phone ? <span><strong>Chidi’s mapping.</strong> Change anything</span> : 'Chidi’s mapping · change anything') : phone ? <span><strong>Chidi’s mapping.</strong> Read only</span> : 'Chidi’s mapping · read only', wait)}
      badge={wait ? <Tag tone="agent" pulse>CHIDI IS WORKING</Tag> : editing ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="done">{s?.worked ? 'Sent for review' : 'Lined up'}</Tag>}
      work={
        wait ? (
          <div className="ac-agent">
            <AgentChecklist agent="chidi" task="Lining up the accounts" status="working" steps={lineupSteps(r)} foot="You can leave this page. Chidi tells you when the mapping is ready for review." />
          </div>
        ) : (
          <>
            <p className="st-line" style={{ minHeight: 0 }}>
              Chidi lined up the trial balance with the approved mapping. An account with no report line is shown “not matched”, never as 0. Chidi suggests a report line for each, with her reason. Accept it or change it, or leave it open for the reviewer, then send it for review. The Finance reviewer checks the mapping at the Review station.
            </p>
            {s && (
              <AttachedFile
                label="Accounts workbook"
                why={<p>The workbook Chidi reads the lookups from. It is kept exactly as it came; attaching another replaces it, and the earlier file stays in the history.</p>}
                rec={s.files.workbook}
                holds={(d) => `${d.tabs} ${d.tabs === 1 ? 'tab' : 'tabs'} · ${d.lookups} ${d.lookups === 1 ? 'lookup' : 'lookups'}`}
                command={commands.find((c) => c.id === IDS.workbook)}
                send={send}
              />
            )}
            {r.mappingFailed && <Callout kind="warning">We couldn’t load the mapped rows.</Callout>}
            <ColHead title="Matched by the approved mapping" note={r.mapping ? `${m.matched} of ${m.total}${more ? ' shown' : ''}` : undefined} />
            <FieldRow label="Matched" why="These accounts already have a report line in the approved mapping from Setup. Nothing is changed here.">
              <RowText label="Matched">{r.mapping ? `${m.matched} accounts` : NOT_YET}</RowText>
            </FieldRow>
            <ColHead title="Accounts with no report line" note={`${m.unmatched.length}`} />
            {editing && ask && m.unmatched.length > 0 && Object.keys(ideas).length === 0 && (
              <FieldRow label="Chidi’s suggestions" bare>
                <span className="ac-pair">
                  <RowText label="Chidi’s suggestions">Chidi has not suggested a line yet.</RowText>
                  <Button kind="secondary" disabled={send.busy || Boolean(ask.disabledReason)} onClick={() => void send.run(ask, {})}>
                    {send.pending === ask.id ? 'Asking Chidi…' : 'Ask Chidi to suggest a line'}
                  </Button>
                  {ask.disabledReason && <span className="st-note">{ask.disabledReason}</span>}
                </span>
              </FieldRow>
            )}
            {m.unmatched.length === 0 && (
              <FieldRow label="None" bare>
                <RowText label="Accounts with no report line">Every account read has a report line.</RowText>
              </FieldRow>
            )}
            {m.unmatched.map((x, i) => {
              const chosen = choice(x.account);
              const idea = ideas[x.account];
              const kept = s?.records.lineup?.data.choices.find((c) => c.account === x.account);
              const was = editing ? (idea ? (chosen === idea.report_line ? null : idea.report_line) : chosen !== null ? NOT_MATCHED : null) : kept?.suggested && kept.report_line !== kept.suggested ? kept.suggested : null;
              const reason = idea?.why ?? kept?.why;
              return (
                <FieldRow
                  key={`${i}-${x.account}`}
                  label={x.account}
                  changed={was !== null ? { was } : null}
                  agent="Chidi"
                  whyHeading={reason ? `why ${idea?.report_line ?? kept?.suggested}?` : 'why not matched?'}
                  why={reason ?? 'This account has no report line in the approved mapping. It stays “not matched” until you choose a line or the reviewer decides; Chidi does not put it anywhere. These choices are for this month only.'}
                >
                  <RowText label={`${x.account} balance`}>
                    <span className="ac-amount">{amountWord(x.amount)}</span>
                    {!editing && <> · {chosen ?? NOT_MATCHED}</>}
                  </RowText>
                  {editing && (
                    // eslint-disable-next-line no-restricted-syntax -- the board's compact one-line choice of a report line, named by aria-label
                    <select className="psl-input st-input" aria-label={`Report line for ${x.account}`} value={chosen ?? ''} onChange={(e) => setPicks({ ...picks, [x.account]: e.target.value === '' ? null : e.target.value })}>
                      <option value="">Leave open for the reviewer</option>
                      {lines0.map((l) => (
                        <option key={l} value={l}>
                          {l}
                        </option>
                      ))}
                    </select>
                  )}
                </FieldRow>
              );
            })}
            <p className="st-foot">Chidi matched and flagged. Approving a mapping is the Finance reviewer’s decision, at the Review station.</p>
          </>
        )
      }
      receipt={
        <Receipt
          title={wait ? 'So far · updates as Chidi works' : 'Mapping · updates as it changes'}
          lines={lines}
          card={phone}
          action={editing ? action(send, command, 'Send for review', () => void send.run(command!, { choices: open.map((x) => ({ account: x.account, report_line: choice(x.account) })) })) : undefined}
          problem={problem}
          note={wait ? 'When Chidi is done the reviewer checks the mapping. Nothing is recorded before that.' : editing ? `Records ${name} and the time. These choices are for this month only. The approved mapping in Setup doesn’t change.` : NOT_POSTED + '. The approved mapping in Setup doesn’t change.'}
          reference={references}
        >
          {s && !wait && <Held items={s.accounting_basis ? [] : s.held.lineup ?? []} />}
        </Receipt>
      }
    />
  );
}

function Review({ r, commands, send, phone, note, setNote, chosen, setChosen, problem, references }: { r: Back; commands: LineActionsProps<Back>['commands']; send: ReturnType<typeof useWorkCommand>; phone: boolean; note: string; setNote: (v: string) => void; chosen: string; setChosen: (v: string) => void; problem: ReactNode; references: ReactNode }) {
  const name = usePersonName();
  const w = r.work;
  const task = firstTask(r);
  const claim = task?.can_claim ? commands.find((c) => c.id === PUBLISH_IDS.claim(task.id)) : undefined;
  const decide = task?.can_decide ? commands.find((c) => c.id === PUBLISH_IDS.decide(task.id)) : undefined;
  const evidence = chosen || (w.review_evidence.length === 1 ? String(w.review_evidence[0].id) : '');
  const parts = partsOf(r);
  const lock = (c: { id: string; disabledReason?: string }) => c.disabledReason ?? send.lockedReason(c.id);
  const verdicts = (['approve', 'return', 'reject'] as const).filter((v) => task?.verdicts.includes(v));
  const press = async (verdict: (typeof verdicts)[number]) => {
    if (!decide || send.busy) return;
    if ((await send.run(decide, decideInputs(verdict, note, evidence))) === 'sent') setNote('');
  };
  const buttons = decide
    ? verdicts.map((v) => ({ label: VERDICT_WORDS[v], kind: v === 'approve' ? ('primary' as const) : ('secondary' as const), reason: lock(decide) ?? decideHeld(v, note, evidence), busy: send.pending === decide.id, busyLabel: 'Working…', disabled: send.busy, onClick: () => void press(v) }))
    : claim
      ? [{ label: claim.label, kind: 'primary' as const, reason: lock(claim), busy: send.pending === claim.id, busyLabel: 'Working…', disabled: send.busy, onClick: () => void send.run(claim) }]
      : [];
  const lines: ReceiptLine[] = [
    { key: 'parts', label: 'Parts reviewed', value: parts.total > 0 ? `${parts.approved} of ${parts.total}` : NOT_YET },
    { key: 'left', label: 'Reviews open', value: String(w.tasks.length), sub: 'Each part is approved on its own' },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'Never from here' },
  ];
  const mine = task !== null;
  return (
    <StationLayout
      id="station-accounting"
      label="Review"
      title={chidi(phone ? <span><strong>What you are reviewing.</strong> Read only</span> : 'What you are reviewing · source, mapping, adjustments')}
      badge={parts.total > 0 && parts.approved === parts.total ? <Tag tone="done">APPROVED</Tag> : mine ? <Tag tone="person">YOUR TURN</Tag> : <Tag tone="waiting">WAITING FOR THE REVIEWER</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            Chidi summarised the source, the mapping and the adjustments. Reviewing is your decision, not Chidi’s. Chidi never approves.
          </p>
          <ColHead title="What you are reviewing" note={mine ? 'Read only, except your decision' : 'Read only'} />
          {w.review_stations.length === 0 && (
            <FieldRow label="Reviews" bare>
              <RowText label="Reviews">No review has been opened yet.</RowText>
            </FieldRow>
          )}
          {w.review_stations.map((s, si) =>
            s.subjects.map((sub, i) => (
              <FieldRow key={`${si}-${i}`} label={s.label} why="Each part of the accounts is reviewed on its own. Approving a part doesn’t publish anything.">
                <RowText label={s.label}>
                  {statusWord(sub.status)}
                  {sub.reviewed_at ? ` · ${formatDayTime(sub.reviewed_at)}` : ''}
                </RowText>
              </FieldRow>
            )),
          )}
          {decide && w.review_evidence.length > 1 && (
            <FieldRow label="Reviewed against" why="The evidence your decision rests on.">
              <ChoiceGroup label="Reviewed against" choices={w.review_evidence.map((e) => ({ value: String(e.id), label: `Evidence ${e.id} · version ${e.version}` }))} value={evidence || null} onChange={setChosen} />
            </FieldRow>
          )}
          {decide && w.review_evidence.length === 0 && <Callout kind="warning">{PUBLISH_TEXT.noEvidence}</Callout>}
          {decide && (
            <div className="ac-block">
              <TextArea label={verdicts.some((v) => v !== 'approve') ? 'Reason, needed only if you send it back' : 'Note'} limit={NOTE_MAX} value={note} onChange={(ev) => setNote(ev.target.value)} />
            </div>
          )}
          <p className="st-foot">You see what the line holds. Chidi never approves.</p>
        </>
      }
      receipt={
        <Receipt
          title="Review · the accounts"
          lines={lines}
          card={phone}
          action={buttons[0]}
          more={buttons.slice(1)}
          problem={problem}
          note={decide ? `Records ${name} and the time. Send back returns it with your note. Nothing is posted to QuickBooks.` : 'Nothing is posted to QuickBooks.'}
          reference={references}
        />
      }
    />
  );
}

function Publish({ r, commands, send, phone, references, problem }: { r: Back; commands: LineActionsProps<Back>['commands']; send: Send; phone: boolean; references: ReactNode; problem: ReactNode }) {
  const name = usePersonName();
  const w = r.work;
  const st = r.stations ?? null;
  const decided = st?.records.publish ?? null;
  const command = commands.find((c) => c.id === IDS.publish);
  const mine = st !== null && st.can.publish && !decided && command !== undefined;
  const p = w.publication;
  const jobs = jobRows(w);
  const board = accountingBoard(w);
  const uncertain = board === 'uncertain';
  const people = st?.recipients ?? [];
  const received = people.filter((x) => x.received_at !== null).length;
  const got = people.length > 0 ? received : (p?.receipt_ids.length ?? null);
  const lines: ReceiptLine[] = [
    { key: 'prepared', label: 'Prepared by', value: st?.records.lineup?.by ?? NOT_YET, sub: st?.records.lineup ? formatDayTime(st.records.lineup.at) : undefined },
    { key: 'publisher', label: 'Published by', value: decided?.by ?? NOT_YET, sub: decided ? formatDayTime(decided.at) : 'Your decision' },
    { key: 'sent', label: 'Sent to', value: people.length > 0 ? `${people.length} ${people.length === 1 ? 'person' : 'people'}` : jobs.length > 0 ? `${jobs.length} ${jobs.length === 1 ? 'delivery' : 'deliveries'}` : NOT_YET },
    { key: 'receipts', label: 'Receipts', value: got === null ? NOT_YET : people.length > 0 ? `${got} of ${people.length}` : String(got), sub: 'Checked by the factory' },
    { key: 'verified', label: 'Verified', value: p ? formatDayTime(p.verified_at) : NOT_YET },
    { key: 'posted', label: 'Posted', value: NOT_POSTED, sub: 'This report is not posted' },
  ];
  const steps = [
    [w.mapping_id, 'Mapped accounts'],
    [w.allocation_id, 'Allocated to business units'],
    [w.formula_id, 'Applied the formula rule'],
    [w.report_version_id, 'Report drafted'],
  ] as const;
  return (
    <StationLayout
      id="station-accounting"
      label="Publish"
      title={chidi(phone ? <span><strong>What goes out.</strong> The accounts</span> : 'What goes out · the accounts')}
      badge={board === 'verified' ? <Tag tone="done">PUBLISHED · RECEIPTS CHECKED</Tag> : uncertain ? <Tag tone="person">CHECK THE DELIVERY</Tag> : decided ? <Tag tone="agent">PUBLISHED · CHECKING RECEIPTS</Tag> : mine && st.publish_ready ? <Tag tone="person">YOUR TURN</Tag> : st?.worked && !decided ? <Tag tone="waiting">NOT READY TO PUBLISH</Tag> : <Tag tone="agent">THE FACTORY IS WORKING</Tag>}
      work={
        <>
          <p className="st-line" style={{ minHeight: 0 }}>
            {p
              ? `${decided ? `${decided.by} published the accounts. ` : ''}The factory published the accounts on ${formatDayTime(p.published_at)} and checks each receipt. It doesn’t resend on its own: a missing receipt is checked first.`
              : decided
                ? `${decided.by} published the accounts on ${formatDayTime(decided.at)}. The factory is sending the PDF and checking each receipt. It doesn’t resend on its own.`
                : st?.worked
                  ? 'Publishing is the Finance Lead’s decision, not Chidi’s. When you publish, the factory sends the PDF and checks that each person received it. Nothing goes out until then.'
                  : 'After every review is approved the factory drafts the report, sends the PDF and checks that each person received it. Nothing goes out before then.'}
          </p>
          {uncertain && <Callout kind="warning">We don’t know if the accounts reached everyone. No new delivery is allowed until this is checked, so nobody gets it twice. {w.can_reconcile ? 'Use Check what happened at the top of the page.' : ''}</Callout>}
          <ColHead title="The report" note={w.calculated_at ? `Calculated ${formatDayTime(w.calculated_at)}` : 'Not calculated yet'} />
          {steps.map(([id, label]) => (
            <FieldRow key={label} label={label}>
              <RowText label={label}>{id !== null ? 'Done' : 'Not yet'}</RowText>
            </FieldRow>
          ))}
          {jobs.length > 0 && <ColHead title="Delivery" note={got === null ? undefined : `${got} receipts`} />}
          {jobs.map((j) => (
            <FieldRow key={j.id} label={j.label} why="The status of this delivery as the factory last read it.">
              <RowText label={j.label}>{j.status}</RowText>
            </FieldRow>
          ))}
          {st && <ColHead title="The pack" note="Saved at its stations" />}
          {st &&
            (
              [
                ['Adjustments', st.records.adjustments],
                ['Notes', st.records.notes],
                ['Balance sheet', st.records.balance],
                ['Budget', st.records.budget],
                ['Income breakdown', st.records.breakdown],
              ] as const
            ).map(([label, rec]) => (
              <FieldRow key={label} label={label}>
                <RowText label={label}>{rec ? `Saved by ${rec.by}, ${formatDayTime(rec.at)}` : 'Not saved yet'}</RowText>
              </FieldRow>
            ))}
          {st && people.length > 0 && <ColHead title="Recipients" note={`${received} of ${people.length} receipts`} />}
          {st &&
            people.map((x) => (
              <FieldRow key={x.name} label={x.name} why="The factory sends the PDF to this person and checks their receipt. It doesn’t resend on its own: a missing receipt is checked first, then you decide.">
                <RowText label={x.name}>{x.received_at ? `Received · ${formatDayTime(x.received_at)}` : 'Sent · no receipt yet'}</RowText>
              </FieldRow>
            ))}
          {st && people.length === 0 && (
            <FieldRow label="Recipients" note="PSL to confirm" why="Who receives the PDF is set by the report’s delivery rules. The factory shows the people it sent to, with each receipt, once it sends.">
              <RowText label="Recipients">{jobs.length > 0 ? `${jobs.length} ${jobs.length === 1 ? 'delivery' : 'deliveries'} sent` : 'Not set here'}</RowText>
            </FieldRow>
          )}
          <FieldRow label="Posted to QuickBooks">
            <RowText label="Posted to QuickBooks">Never. This report is not posted.</RowText>
          </FieldRow>
          <p className="st-foot">The factory checks receipts. A missing one is investigated before anything is sent again.</p>
        </>
      }
      receipt={
        <Receipt
          title="Publication · the accounts"
          lines={lines}
          card={phone}
          action={mine ? action(send, command, 'Publish the accounts', () => void send.run(command!, {})) : undefined}
          problem={problem}
          note={mine ? `Records ${name} and the time. The factory then sends the PDF and checks every recipient got it. Nothing is posted to QuickBooks.` : 'Nothing is posted to QuickBooks.'}
          reference={references}
        >
          {st && !decided && <Held items={st.held.publish ?? []} />}
        </Receipt>
      }
    />
  );
}

'use client';

// 14 Dec 2026 (FL4 Fixed assets boards 1 to 5): the fixed asset line's work page, one station on screen at a time. Register: Chidi has read the
// register and rolled the cost forward; the person checks it, may add a missing purchase date (with its proof) and sends it for review.
// Review the register: the reviewer sees what was found and approves or sends it back. Schedule: the factory works out depreciation. Review the
// schedule: depreciation and net book value by class, with what the totals leave out. Reviewed: what the factory checked. Unknown stays
// Unknown, never 0; the depreciation rules read "PSL to confirm" until Setup holds them. Which control is drawn is the reads' answer; sending,
// the press lock and error words are useWorkCommand's, and a result is told from the re-read, never from the 200.
import { useState, type ReactNode } from 'react';

import { Button, DateField, FileUpload, Select, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { BASES, datesHeld, datesInputs, emptyDates, IDS as ASSET_IDS, openingHeld, openingInputs, emptyOpening, reviewInputs, type ReviewForm } from '@/features/fixed-assets/assetsModel';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { Chain, chidi, DecisionFields, Fact, Figures, Foot, Handover, LOCKED, millions, naira, plain, plural, PSL_TO_CONFIRM, Steps, ToConfirm, UNKNOWN, useDecision, when, dayOf, type ChainRow } from '../line-stations/common';
import { NEWER, NOTE, RECORD, reviewFormsOf, STATIONS, stationOf, TEXT, type PpeRead, type PpeStation, type Readback } from './model';

import '@/features/stations/stations.css';

const IDS = [RECORD, NOTE, NEWER, ...Object.values(ASSET_IDS)];
type Register = NonNullable<PpeRead['register']>;
const KEEP = [
  { value: 'leave', label: 'Leave unknown' },
  { value: 'add', label: 'Add a date' },
];

export function PpeStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const st = r.st;
  const station: PpeStation = STATIONS.find((s) => s === viewed) ?? stationOf(st);
  const [pressed, setPressed] = useState('');
  const decision = useDecision();
  const byId = (id: string) => commands.find((c) => c.id === id);
  const locked = IDS.some((id) => send.lockedReason(id) !== null);
  useToastWhen(send.notice?.kind === 'success' ? 'Recorded.' : null);
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  const problem = notice ? [notice.text, notice.detail].filter(Boolean).join(' ') : null;

  const records = useReference([
    {
      key: 'register',
      label: 'Asset register',
      body: (
        <p className="st-line">
          {st.register ? `${plural(st.register.assets, 'asset', 'assets')} · as of ${st.register.as_of} · kept as it was supplied.` : 'The register is not shown to you.'}
        </p>
      ),
    },
    { key: 'rules', label: 'Depreciation policy', body: <p className="st-line">{st.rules === 'confirmed' ? 'Depreciation rates and rules are set in Setup.' : `Rates, capitalisation and useful lives are read from Setup. Chidi can’t change them and ${PSL_TO_CONFIRM.toLowerCase()} them.`}</p> },
  ]);

  const action = (c: CommandDescriptor, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void): PrimaryAction => ({
    label,
    kind,
    reason: c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? LOCKED : null) ?? held,
    busy: send.pending === c.id && pressed === label && !send.lockedReason(c.id),
    busyLabel: 'Working…',
    disabled: send.busy,
    onClick: () => {
      setPressed(label);
      onClick();
    },
  });

  const evidence = (r.assets?.review_evidence ?? []).map((e) => ({ value: String(e.id), label: `${e.kind.replaceAll('_', ' ')} · version ${e.version}` }));
  const common = { st, phone, reference: records.links };

  return (
    <ReceiptProblem.Provider value={problem}>
      <div className="wr-actions fls">
        {byId(NEWER) && (
          <Fact tone="held" lead={<strong>A newer register was recorded for this month.</strong>} mark="!">
            <Button busy={send.pending === NEWER} disabled={send.busy || locked} onClick={() => void send.run(byId(NEWER)!)}>{byId(NEWER)!.label}</Button>
          </Fact>
        )}
        {station === 'register' && (
          <RegisterStation
            {...common}
            send={send}
            action={byId(RECORD) ? action(byId(RECORD)!, 'Send the register for review', 'primary', st.investigated ? null : TEXT.notInvestigated, () => void send.run(byId(RECORD)!)) : undefined}
            dates={byId(ASSET_IDS.dates)}
            opening={byId(ASSET_IDS.opening)}
            evidence={evidence}
            pressAction={action}
          />
        )}
        {station === 'review_register' && <ReviewRegister {...common} r={r} decision={decision} evidence={evidence} send={send} command={byId(ASSET_IDS.review)} pressAction={action} />}
        {station === 'prepare' && <PrepareStation {...common} send={send} note={byId(NOTE)} pressAction={action} />}
        {station === 'review' && <ReviewSchedule {...common} r={r} decision={decision} evidence={evidence} send={send} command={byId(ASSET_IDS.review)} pressAction={action} />}
        {station === 'verify' && <ReviewedStation {...common} r={r} />}
        {records.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { st: PpeRead; phone: boolean; reference: ReactNode };
type Send = ReturnType<typeof useWorkCommand>;
type Press = (c: CommandDescriptor, label: string, kind: PrimaryAction['kind'], held: string | null, onClick: () => void) => PrimaryAction;

const lines = (...rows: [string, ReactNode, ReactNode?][]): ReceiptLine[] => rows.map(([label, value, sub]) => ({ key: label, label, value, sub }));
const countWords = (n: number) => (n === 1 ? '1 asset' : `${n} assets`);

/** What Chidi found in the register, as the cost's own roll-forward: October closing, what was added, what was disposed of, November closing. */
function RollForward({ reg }: { reg: Register }) {
  const none = reg.disposed.count === 0;
  return (
    <>
      <ColHead title="Cost roll-forward" note="From the register" />
      <Figures
        label="Cost roll-forward"
        head={['Line', 'Amount', 'From']}
        rows={[
          ['Opening cost', naira(reg.opening_cost), 'The register’s opening balances'],
          ['Added in the period', naira(reg.added.cost), reg.added.count > 0 ? `${countWords(reg.added.count)} in the register’s events` : 'None recorded'],
          ['Disposed', none ? 'None recorded' : naira(reg.disposed.cost), 'The register’s events'],
        ]}
        foot={['Closing cost', naira(reg.closing_cost), reg.ties === null ? UNKNOWN : reg.ties ? 'Matches the register · Ties' : `Does not match the register’s ${naira(reg.control_cost)}`]}
      />
    </>
  );
}

function Added({ reg }: { reg: Register }) {
  if (reg.added.by_category.length === 0) return null;
  return (
    <>
      <ColHead title="New this period" note={`${countWords(reg.added.count)} · from the register`} />
      {reg.added.by_category.map((c) => (
        <FieldRow key={c.category} label={c.category} agent="Chidi" whyHeading="why these are new." why={`The register’s events record an addition for ${countWords(c.assets)} in this category, ${c.cost === null ? 'with a cost that is not known' : `at ${naira(c.cost)} in all`}.`}>
          <RowText label={`${c.category}, added`}>
            <strong>{countWords(c.assets)}</strong> <span className="fls-aside">Added in the period · {naira(c.cost)}</span>
          </RowText>
        </FieldRow>
      ))}
    </>
  );
}

// --- station 1: the register ----------------------------------------------------------------------------------------------------

function RegisterStation({ st, phone, reference, send, action, dates, opening, evidence, pressAction }: Common & { send: Send; action?: PrimaryAction; dates?: CommandDescriptor; opening?: CommandDescriptor; evidence: { value: string; label: string }[]; pressAction: Press }) {
  const reg = st.register;
  const returned = st.stage === 'returned';
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [form, setForm] = useState(emptyDates);
  const [reopen, setReopen] = useState(emptyOpening);
  const opened = Object.keys(choice).find((k) => choice[k] === 'add') ?? null;
  const unknown = reg ? reg.undated.length : 0;
  const datesPress = dates ? pressAction(dates, 'Record the date', 'secondary', datesHeld(evidence.length, form), () => void send.run(dates, datesInputs(form)).then((o) => o === 'sent' && (setForm(emptyDates()), setChoice({})))) : null;
  const reopenPress = opening ? pressAction(opening, 'Correct and resubmit', 'primary', openingHeld(reopen), () => void send.run(opening, openingInputs(reopen)).then((o) => o === 'sent' && setReopen(emptyOpening()))) : null;
  const sentLine = st.sent ? `Sent for review by ${st.sent.by} on ${when(st.sent.at)}.` : null;
  const lines_ = reg
    ? lines(
        ['Register', countWords(reg.assets), naira(reg.closing_cost)],
        ['Cost roll-forward', reg.ties === null ? UNKNOWN : reg.ties ? 'Ties' : 'Does not tie', 'Opening cost plus what moved, against the register'],
        ['New this period', reg.added.count, reg.added.by_category.map((c) => c.category).join(' and ') || 'None'],
        ['Disposals', reg.disposed.count === 0 ? 'None recorded' : reg.disposed.count, 'From the register'],
        ['Purchase dates', unknown === 0 ? 'All given' : `${unknown} unknown`, unknown === 0 ? undefined : 'Left unknown, not guessed'],
      )
    : [];
  return (
    <StationLayout
      id="station-register"
      label="Register"
      title={chidi(phone ? 'Chidi’s register check' : 'Chidi’s register check · change anything', !st.investigated)}
      badge={<Tag tone={st.investigated ? 'neutral' : 'agent'} pulse={!st.investigated}>{st.investigated ? 'Draft' : 'WORKING'}</Tag>}
      work={
        !st.investigated || !reg ? (
          <>
            <Steps label="What Chidi is checking" steps={[{ text: 'Reading the asset register', detail: reg ? countWords(reg.assets) : undefined, state: 'Working' }, { text: 'Rolling the cost forward', detail: 'Against the previous schedule', state: 'Not yet' }, { text: 'Looking for assets with no purchase date', state: 'Not yet' }]} />
            <Foot>Chidi checks and rolls forward. Nothing is needed from you until it has finished.</Foot>
          </>
        ) : (
          <>
            {returned && st.register_review && (
              <Fact tone="held" lead={<strong>The reviewer sent the register back</strong>} mark="!">
                <span className="fls-aside">“{st.register_review.note || 'No reason given.'}” · {st.register_review.by}, {dayOf(st.register_review.at)}</span>
              </Fact>
            )}
            <Handover lead={`${st.header.preparer ?? 'The preparer'} added the ${st.header.period ?? ''} asset register.`}>
              Chidi rolled the cost forward and checked every asset. {reg.ties === true ? 'Cost ties.' : reg.ties === false ? 'Cost does not tie to the register.' : 'Whether cost ties is not known.'}{' '}
              {unknown > 0 ? `${plural(unknown, 'asset has', 'assets have')} no purchase date, and Chidi won’t guess one. ` : ''}Check it, change anything, then send the register for review.
            </Handover>
            <ColHead title="The register" note={`${countWords(reg.assets)} · kept unchanged · attached`} />
            <FieldRow label="Asset register" agent="Chidi" whyHeading="what I read." why={`The register as supplied, as of ${reg.as_of}. It is kept exactly as it was given; Chidi changes nothing in it.`}>
              <RowText label="Asset register">
                <strong>{countWords(reg.assets)}</strong> <span className="fls-aside">{reg.completeness === 'complete' ? 'Complete' : `Population ${reg.completeness}`} · as of {reg.as_of}</span>
              </RowText>
              <Tag tone="done">Attached</Tag>
            </FieldRow>
            <RollForward reg={reg} />
            <Added reg={reg} />
            {unknown > 0 && (
              <>
                <ColHead title="Purchase dates" note={`${plural(unknown, 'asset has', 'assets have')} none · never guessed`} />
                {reg.undated.map((a) => (
                  <div key={a.asset_id}>
                    <FieldRow label={a.asset_id} agent="Chidi" whyHeading="why I can’t date it." why={`The register has no purchase date for this asset (${a.category}). Depreciation can’t be worked out without one, so it shows as “not calculated”, not zero.`}>
                      <ChoiceGroup label={`${a.asset_id}, purchase date`} choices={dates ? KEEP : KEEP.slice(0, 1)} value={choice[a.asset_id] ?? 'leave'} onChange={(v) => setChoice(v === 'add' ? { [a.asset_id]: 'add' } : {})} />
                      <span className="fls-aside">{a.category}</span>
                    </FieldRow>
                    {opened === a.asset_id && dates && (
                      <div className="fls-inline" role="group" aria-label={`Add a purchase date for ${a.asset_id}`}>
                        <DateField label="Delivery date" optional value={form.delivery} onChange={(v) => setForm({ ...form, assetId: a.asset_id, delivery: v })} />
                        <DateField label="In-service date" optional value={form.service} onChange={(v) => setForm({ ...form, assetId: a.asset_id, service: v })} />
                        <Select label="How the fraction is decided" placeholder="Choose one" options={BASES} value={form.basis || undefined} onChange={(v) => setForm({ ...form, assetId: a.asset_id, basis: v })} />
                        <Select label="Evidence" placeholder="Choose the evidence" options={evidence} value={form.evidenceId || undefined} onChange={(v) => setForm({ ...form, assetId: a.asset_id, evidenceId: v })} />
                        <FileUpload label="Proof (PDF)" accept={['.pdf']} state={form.file ? { status: 'uploaded', name: form.file.name, size: form.file.size } : { status: 'empty' }} onFile={(f) => setForm({ ...form, assetId: a.asset_id, file: f })} onRemove={() => setForm({ ...form, file: null })} />
                        {datesPress && (
                          <Button kind="secondary" disabled={datesPress.reason !== null || datesPress.busy} busy={datesPress.busy} busyLabel="Working…" onClick={datesPress.onClick}>
                            Record the date
                          </Button>
                        )}
                        {datesPress?.reason && <p className="fls-aside">{datesPress.reason}</p>}
                      </div>
                    )}
                  </div>
                ))}
              </>
            )}
            <FieldRow label="Depreciation rules" bare agent="Chidi" whyHeading="why I leave these to you." why="Capitalisation and useful-life questions are Finance’s, so Chidi leaves them to you. Chidi reads the rates from Setup and cannot change them.">
              <RowText label="Depreciation rules">
                <strong>Depreciation rules</strong>{' '}
                <span className="fls-aside">{st.rules === 'confirmed' ? 'Set in Setup' : 'Rates, capitalisation and useful lives are read from Setup. Chidi can’t change them and PSL hasn’t confirmed them.'}</span>
              </RowText>
              {st.rules !== 'confirmed' && <span className="st-note">{PSL_TO_CONFIRM}</span>}
            </FieldRow>
            {returned && reopenPress && (
              <section className="fls-decide" aria-label="Correct and resubmit">
                <ColHead title="Answer the return" note="A corrected proof" />
                <TextArea label="Why the proof is corrected" maxLength={2000} value={reopen.reason} onChange={(e) => setReopen({ ...reopen, reason: e.target.value })} />
                <FileUpload label="Proof (PDF)" accept={['.pdf']} state={reopen.file ? { status: 'uploaded', name: reopen.file.name, size: reopen.file.size } : { status: 'empty' }} onFile={(f) => setReopen({ ...reopen, file: f })} onRemove={() => setReopen({ ...reopen, file: null })} />
              </section>
            )}
            <Foot>Chidi checks and rolls forward. Capitalisation and useful-life questions are Finance’s, so Chidi leaves them to you.</Foot>
          </>
        )
      }
      receipt={
        <Receipt
          title="Register · updates as you change"
          lines={lines_}
          card={phone}
          action={returned ? (reopenPress ?? undefined) : action}
          note={
            sentLine ??
            (returned
              ? 'Records you and the time. The returned register stays in the history.'
              : 'Records you and the time. Keeps the register and the previous schedule. The Fixed asset reviewer reviews the register next.')
          }
          back={
            choice && Object.keys(choice).length > 0 ? (
              <Button kind="link" onClick={() => (setChoice({}), setForm(emptyDates()))}>
                Back to Chidi’s draft
              </Button>
            ) : undefined
          }
          reference={reference}
        >
          <ToConfirm
            items={
              st.rules === 'confirmed'
                ? []
                : [
                    { what: 'Depreciation rates and rules', state: 'Not confirmed.' },
                    { what: 'Depreciation for undated assets', state: 'Not set.' },
                  ]
            }
          />
        </Receipt>
      }
    />
  );
}

// --- station 2: review the register -------------------------------------------------------------------------------------------

/** One review's buttons: Approve and Send back; with two reviews open (the register and its dates) each says which. */
function decisionButtons(forms: ReviewForm[], decision: ReturnType<typeof useDecision>, send: Send, command: CommandDescriptor | undefined, press: Press, attached: string | null) {
  if (!command) return { primary: undefined, more: [] as PrimaryAction[] };
  const several = forms.length > 1;
  const evidenceHeld = !attached && decision.evidence === undefined ? 'Choose the evidence for this decision.' : null;
  const out: PrimaryAction[] = [];
  for (const f of forms) {
    for (const v of f.verdicts) {
      if (v.verdict !== 'approve' && v.verdict !== 'return') continue;
      const noun = f.option.purpose === 'basis' ? 'dates' : f.option.purpose;
      const label = v.verdict === 'approve' ? (several ? `Approve ${noun}` : 'Approve') : several ? `Send ${noun} back` : 'Send back';
      const held = evidenceHeld ?? (v.verdict === 'return' && decision.note.trim() === '' ? 'Write the reason for sending it back.' : null);
      out.push(press(command, label, v.verdict === 'approve' ? 'primary' : 'secondary', held, () => void send.run(command, reviewInputs(f.option, v.verdict, attached ? '' : (decision.evidence ?? ''), decision.note)).then((o) => o === 'sent' && decision.reset())));
    }
  }
  return { primary: out.find((a) => a.kind === 'primary'), more: out.filter((a) => a.kind !== 'primary') };
}

function ReviewRegister({ st, phone, reference, r, decision, evidence, send, command, pressAction }: Common & { r: Readback; decision: ReturnType<typeof useDecision>; evidence: { value: string; label: string }[]; send: Send; command?: CommandDescriptor; pressAction: Press }) {
  const reg = st.register;
  const forms = reviewFormsOf(r).filter((f) => f.option.purpose === 'register' || f.option.purpose === 'basis');
  const { primary, more } = decisionButtons(forms, decision, send, command, pressAction, st.attached);
  const mine = forms.length > 0;
  const approved = st.register_review?.verdict === 'approve';
  const unknown = reg ? reg.undated.length : 0;
  const changed = r.assets ? r.assets.date_attachment_ids.length : 0;
  const chain: ChainRow[] = [
    { key: 'prep', mark: st.sent ? 'done' : 'next', who: <>Prepared by · {st.header.preparer ?? UNKNOWN}</>, what: st.sent ? `Sent · ${when(st.sent.at)}` : 'Not sent yet' },
    { key: 'review', mark: approved ? 'done' : mine ? 'you' : 'next', who: <>Fixed asset reviewer{mine ? ' · you' : ''}</>, what: approved ? `Approved · ${st.register_review?.by}, ${dayOf(st.register_review!.at)}` : mine ? 'Your review is needed' : st.reviewers.length > 0 ? `Waiting for ${st.reviewers.join(', ')}` : 'Waiting for the Fixed asset reviewer' },
    { key: 'factory', mark: 'next', who: 'The factory', what: 'Works out depreciation' },
  ];
  return (
    <StationLayout
      id="station-review_register"
      label="Review the register"
      title={plain(phone ? 'The asset register' : 'What you are reviewing · the asset register')}
      badge={approved ? <Tag tone="done">APPROVED</Tag> : undefined}
      work={
        !reg ? (
          <Fact lead={<strong>The register is not shown to you</strong>}>
            <span className="fls-aside">Only people who may report on fixed assets see its figures.</span>
          </Fact>
        ) : (
          <>
            <Handover lead={st.sent ? `${st.sent.by} sent the register on ${when(st.sent.at)}.` : 'The register has not been sent for review yet.'}>
              Chidi checked it. Unknown dates are not guessed: you can supply them or accept them as unknown. The decision is yours.
            </Handover>
            <ColHead title={`What ${st.header.preparer ?? 'the preparer'} changed from Chidi’s draft`} note={changed === 0 ? 'Nothing' : plural(changed, 'date added', 'dates added')} />
            <FieldRow label="Changes" bare>
              <RowText label="Changes">{changed === 0 ? `${st.header.preparer ?? 'The preparer'} left the ${plural(unknown, 'purchase date', 'purchase dates')} unknown. No value was changed.` : `${plural(changed, 'purchase date was', 'purchase dates were')} added with proof. Nothing else was changed.`}</RowText>
            </FieldRow>
            <ColHead title="What you are reviewing" note="Read only" />
            <FieldRow label="Assets" agent="Chidi" whyHeading="what I counted." why="The assets in the register as supplied, and the register’s own closing cost.">
              <RowText label="Assets">
                <strong>{countWords(reg.assets)}</strong> <span className="fls-aside">{naira(reg.closing_cost)} · Cost</span>
              </RowText>
            </FieldRow>
            <FieldRow label="Cost roll-forward" agent="Chidi" whyHeading="how it adds up." why={`Opening cost ${naira(reg.opening_cost)} plus what the register’s events moved gives ${naira(reg.closing_cost)}; the register’s own closing control is ${naira(reg.control_cost)}.`}>
              <RowText label="Cost roll-forward">
                <strong>{reg.ties === null ? UNKNOWN : reg.ties ? 'Ties to the register' : 'Does not tie to the register'}</strong> <span className="fls-aside">Opening {naira(reg.opening_cost)} + added {naira(reg.added.cost)}</span>
              </RowText>
            </FieldRow>
            <FieldRow label="New this period" agent="Chidi" whyHeading="what is new." why="Additions recorded as events in the register for this period.">
              <RowText label="New this period">
                <strong>{countWords(reg.added.count)}</strong> <span className="fls-aside">{reg.added.by_category.map((c) => `${c.assets} ${c.category.toLowerCase()}`).join(', ') || 'None'}</span>
              </RowText>
            </FieldRow>
            <FieldRow label="Disposals" agent="Chidi" whyHeading="what left." why="Disposals recorded as events in the register for this period.">
              <RowText label="Disposals">
                <strong>{reg.disposed.count === 0 ? 'None recorded' : countWords(reg.disposed.count)}</strong> <span className="fls-aside">From the register</span>
              </RowText>
            </FieldRow>
            <FieldRow label="Purchase dates" agent="Chidi" whyHeading="which assets." why={unknown === 0 ? 'Every asset has a purchase date.' : `${reg.undated.map((a) => a.asset_id).join(' · ')}. Their depreciation shows as “not calculated” until a date is given.`}>
              <RowText label="Purchase dates">
                <strong>{unknown === 0 ? 'All given' : `${unknown} unknown`}</strong> <span className="fls-aside">{unknown === 0 ? '' : 'Left unknown'}</span>
              </RowText>
            </FieldRow>
            {mine && <DecisionFields decision={decision} evidence={evidence} attached={st.attached} />}
            <Foot>You see what was changed from Chidi’s draft. Chidi never approves.</Foot>
          </>
        )
      }
      receipt={
        <Receipt
          title="Review · the asset register"
          lines={reg ? lines(['Cost', countWords(reg.assets), naira(reg.closing_cost)], ['Roll-forward', reg.ties === null ? UNKNOWN : reg.ties ? 'Ties' : 'Does not tie', 'Against the register'], ['Purchase dates', unknown === 0 ? 'All given' : `${unknown} unknown`, 'Not guessed']) : []}
          card={phone}
          action={primary}
          more={more}
          note={mine ? 'Records you and the time. Send back goes to the preparer with your reason.' : approved ? 'The register is approved.' : 'Only the Fixed asset reviewer decides this. This page changes nothing for you.'}
          reference={reference}
        >
          <Chain rows={chain} />
        </Receipt>
      }
    />
  );
}

// --- station 3: the schedule (the factory is working) ----------------------------------------------------------------------------

function PrepareStation({ st, phone, reference, send, note, pressAction }: Common & { send: Send; note?: CommandDescriptor; pressAction: Press }) {
  const reg = st.register;
  const working = st.stage === 'calculation';
  const returned = st.stage === 'returned';
  const sched = st.schedule;
  const unknown = reg ? reg.undated.length : 0;
  const fix = st.correction?.newer_version ? null : st.correction;
  const [chosen, setChosen] = useState('');
  const [why, setWhy] = useState('');
  const notePress =
    note && fix
      ? pressAction(note, 'Use this accounting note', 'primary', chosen === '' ? 'Choose the accounting note.' : why.trim() === '' ? 'Say why you chose it.' : null, () =>
          void send
            .run(note, { source: { register_id: fix.register_id, prior_id: fix.prior_id, ledger_id: Number(chosen) }, reason: why.trim() })
            .then((o) => o === 'sent' && (setChosen(''), setWhy(''))),
        )
      : null;
  return (
    <StationLayout
      id="station-prepare"
      label="Schedule"
      title={plain(returned ? 'The schedule was sent back' : 'The schedule is being prepared')}
      badge={<Tag tone={returned ? 'waiting' : 'agent'} pulse={working}>{returned ? 'RETURNED' : 'THE FACTORY IS WORKING'}</Tag>}
      work={
        <>
          {returned && st.schedule_review && (
            <Fact tone="held" lead={<strong>The reviewer sent the schedule back</strong>} mark="!">
              <span className="fls-aside">“{st.schedule_review.note || 'No reason given.'}” · {st.schedule_review.by}, {dayOf(st.schedule_review.at)}</span>
            </Fact>
          )}
          {st.hold && (
            <Fact tone="held" lead={<strong>The schedule is held</strong>} mark="!">
              <span className="fls-aside">{st.hold}</span>
            </Fact>
          )}
          {fix && (
            <section className="fls-decide" aria-label="Choose the accounting note">
              <ColHead title="Choose the accounting note" note="Needed to finish the schedule" />
              <Select label="Accounting note" placeholder="Choose the accounting note" options={fix.notes.map((n) => ({ value: String(n.id), label: n.label }))} value={chosen || undefined} onChange={setChosen} />
              <TextArea label="Why this note" maxLength={2000} value={why} onChange={(e) => setWhy(e.target.value)} />
            </section>
          )}
          <ColHead title="The factory is preparing the schedule" note={fix || st.hold ? 'Waiting on the step above' : 'Nothing is needed from you now'} />
          <Steps
            label="What the factory is doing"
            steps={[
              { text: 'Rolling the cost forward', detail: reg?.ties === false ? 'Does not agree to the register' : 'Agrees to the register', state: 'Done' },
              { text: 'Working out depreciation by class', detail: st.rules === 'confirmed' ? 'With the rates in Setup' : `Rates in Setup: ${PSL_TO_CONFIRM}`, state: sched === null && working ? 'Working' : 'Not yet' },
              { text: 'Adding up net book value', detail: 'After depreciation', state: 'Not yet' },
              { text: 'Chidi drafts the accounting note', detail: 'One page, for the reviewer', state: 'Not yet' },
            ]}
          />
          {unknown > 0 && (
            <Fact tone="held" lead={<strong>{plural(unknown, 'asset has', 'assets have')} no purchase date.</strong>}>
              <span className="fls-aside">They are in cost, but their depreciation will show as “not calculated”, not zero.</span>
            </Fact>
          )}
          <Foot>You can leave this page. {st.reviewers.length > 0 ? `${st.reviewers.join(', ')} is` : 'The Fixed asset reviewer is'} told when the schedule is ready to review.</Foot>
        </>
      }
      receipt={
        <Receipt
          title="So far · updates as the factory works"
          lines={lines(
            ['Cost, closing', naira(reg?.closing_cost), reg?.ties === false ? 'Does not agree to the register' : 'Agrees to the register'],
            ['Depreciation', UNKNOWN, 'Not worked out yet'],
            ['Net book value', UNKNOWN, 'Not worked out yet'],
            ['Next', 'The Fixed asset reviewer', 'When the schedule is ready'],
          )}
          card={phone}
          action={notePress ?? undefined}
          note={notePress ? 'Records you and the time. The factory then prepares the schedule again.' : 'Nothing is needed from you now. You will be told when it is someone’s turn.'}
          reference={reference}
        >
          <ToConfirm items={st.rules === 'confirmed' ? [] : [{ what: 'Depreciation rates', state: 'Read from Setup. Not confirmed.' }]} />
        </Receipt>
      }
    />
  );
}

// --- station 4: review the schedule ---------------------------------------------------------------------------------------------

function ReviewSchedule({ st, phone, reference, r, decision, evidence, send, command, pressAction }: Common & { r: Readback; decision: ReturnType<typeof useDecision>; evidence: { value: string; label: string }[]; send: Send; command?: CommandDescriptor; pressAction: Press }) {
  const sc = st.schedule;
  const forms = reviewFormsOf(r).filter((f) => f.option.purpose === 'schedule');
  const { primary, more } = decisionButtons(forms, decision, send, command, pressAction, st.attached);
  const mine = forms.length > 0;
  const note = r.assets?.accounting_note_url ?? null;
  const chain: ChainRow[] = [
    { key: 'reg', mark: 'done', who: <>Register approved{st.register_review ? ` · ${st.register_review.by}` : ''}</>, what: st.register_review ? dayOf(st.register_review.at) : '' },
    { key: 'review', mark: mine ? 'you' : 'next', who: <>Fixed asset reviewer{mine ? ' · you' : ''}</>, what: mine ? 'Your review is needed' : st.reviewers.length > 0 ? `Waiting for ${st.reviewers.join(', ')}` : 'Waiting for the Fixed asset reviewer' },
    { key: 'factory', mark: 'next', who: 'The factory', what: 'Checks it agrees to the register' },
  ];
  return (
    <StationLayout
      id="station-review"
      label="Review the schedule"
      title={plain(phone ? 'The asset schedule' : 'What you are reviewing · the asset schedule')}
      work={
        !sc ? (
          <Fact lead={<strong>The schedule is not shown to you</strong>}>
            <span className="fls-aside">Only people who may report on fixed assets see its figures.</span>
          </Fact>
        ) : (
          <>
            <Handover lead="The factory worked out the schedule with the policy rates.">
              Chidi explains the calculation; it doesn’t do it. {sc.undated_assets > 0 ? `${plural(sc.undated_assets, 'asset has', 'assets have')} no purchase date, so their depreciation shows as not calculated. The totals below are before them.` : 'Every asset has a purchase date.'}
            </Handover>
            <ColHead title="By class" note="Naira · read only" />
            <Figures
              label="Depreciation and net book value by class"
              head={['Class', 'Depreciation', 'Net book value']}
              rows={sc.by_class.map((c) => [c.category, c.charge === null ? 'Not calculated' : naira(c.charge), c.book_value === null ? 'Not calculated' : naira(c.book_value)])}
              foot={['Total', naira(sc.charge_known), naira(sc.book_value_known)]}
            />
            <FieldRow label="How it was worked out" bare agent="Chidi" whyHeading="why these amounts." why={`The factory applied the policy rate for each class to the cost of each dated asset. Chidi explains it; the factory calculates it. ${st.rules === 'confirmed' ? '' : `Policy rates and useful lives: ${PSL_TO_CONFIRM}.`}`}>
              <RowText label="How it was worked out">Each class’s depreciation and net book value are the factory’s sums over its assets.</RowText>
              {st.rules !== 'confirmed' && <span className="st-note">{PSL_TO_CONFIRM}</span>}
            </FieldRow>
            {sc.unknown_assets > 0 && (
              <>
                <ColHead title="What the totals leave out" note="Not zero" />
                <FieldRow label={plural(sc.unknown_assets, 'asset', 'assets')} agent="Chidi" whyHeading="why these are left out." why="These assets have no figure for this period, so the factory shows them as not calculated rather than guessing. The totals change when what is missing is given.">
                  <RowText label="Assets left out">
                    <strong>In cost</strong> <span className="fls-aside">Depreciation not calculated · totals change when dates are given</span>
                  </RowText>
                </FieldRow>
              </>
            )}
            <FieldRow label="Cost" agent="Chidi" whyHeading="what it agrees to." why="The schedule’s closing cost against the register’s own closing control.">
              <RowText label="Cost">
                <strong>{naira(sc.cost)}</strong> <span className="fls-aside">{sc.ties === null ? UNKNOWN : sc.ties ? 'Agrees to the register' : 'Does not agree to the register'}</span>
              </RowText>
            </FieldRow>
            {note && (
              <FieldRow label="Accounting note" agent="Chidi" whyHeading="what the note is." why="Chidi’s one-page note for the reviewer, from the Finance mapping this schedule is linked to.">
                <RowText label="Accounting note">
                  <a className="psl-link" href={note} target="_blank" rel="noopener noreferrer">
                    Open the note
                  </a>
                </RowText>
              </FieldRow>
            )}
            {mine && <DecisionFields decision={decision} evidence={evidence} attached={st.attached} />}
            <Foot>Chidi explains; the factory calculates; you decide. Nothing is posted.</Foot>
          </>
        )
      }
      receipt={
        <Receipt
          title="Review · the asset schedule"
          lines={sc ? lines(['Cost', naira(sc.cost), 'Closing, agrees to the register'], ['Depreciation', naira(sc.charge_known), sc.undated_assets > 0 ? `For the period, before the ${sc.undated_assets} left out` : 'For the period'], ['Net book value', naira(sc.book_value_known), sc.undated_assets > 0 ? `Before the ${sc.undated_assets} left out` : undefined]) : []}
          card={phone}
          action={primary}
          more={more}
          note={mine ? 'Records you and the time. Send back goes to the preparer with your reason. Nothing is posted.' : 'Only the Fixed asset reviewer decides this. This page changes nothing for you.'}
          reference={reference}
        >
          <ToConfirm items={st.rules === 'confirmed' ? [] : [{ what: 'Depreciation rates and useful lives', state: 'The figures here follow Setup, which PSL has not confirmed.' }]} />
          <Chain rows={chain} />
        </Receipt>
      }
    />
  );
}

// --- station 5: reviewed ------------------------------------------------------------------------------------------------------

function ReviewedStation({ st, phone, reference, r }: Common & { r: Readback }) {
  const sc = st.schedule;
  const rv = st.schedule_review;
  const note = r.assets?.accounting_note_url ?? null;
  return (
    <StationLayout
      id="station-verify"
      label="Reviewed"
      title={plain('The asset schedule · reviewed')}
      badge={<Tag tone="done">Reviewed</Tag>}
      work={
        <>
          <Handover lead={rv ? `${rv.by} approved the asset schedule on ${when(rv.at)}.` : 'The asset schedule is reviewed.'}>The factory checked the result.</Handover>
          <ColHead title="What was checked" note="By the factory" />
          <Fact mark="✓" lead={<strong>The schedule agrees to the register</strong>}>
            <span className="fls-aside">{sc ? `Cost ${naira(sc.cost)} ${sc.ties === false ? 'does not agree' : 'on both'}` : ''}</span>
            <Tag tone="done">Checked</Tag>
          </Fact>
          {note && (
            <Fact mark="✓" lead={<strong>The accounting note is attached</strong>}>
              <a className="psl-link" href={note} target="_blank" rel="noopener noreferrer">
                Open the note
              </a>
              <Tag tone="done">Checked</Tag>
            </Fact>
          )}
          <ColHead title="Still open" note="Carried forward, not hidden" />
          {sc && sc.unknown_assets > 0 ? (
            <FieldRow label={plural(sc.unknown_assets, 'asset', 'assets')} agent="Chidi" whyHeading="why this stays open." why="Depreciation is not calculated for these assets because a figure is missing. They stay flagged until it is given.">
              <RowText label="Assets still open">
                <strong>Depreciation not calculated</strong> <span className="fls-aside">Stays flagged until their purchase dates are given.</span>
              </RowText>
            </FieldRow>
          ) : (
            <Fact lead={<strong>Nothing is left open</strong>} />
          )}
          <Fact lead={<strong>Posted</strong>}>
            <span className="fls-aside">Nothing. Nothing was posted to the ledger.</span>
          </Fact>
          <Foot>Approved by the Fixed asset reviewer. Nothing more is needed on this line for this period.</Foot>
        </>
      }
      receipt={
        <Receipt
          title="Schedule · approved"
          lines={sc ? lines(['Cost', naira(sc.cost), 'Closing'], ['Net book value', naira(sc.book_value_known), sc.undated_assets > 0 ? `Before the ${sc.undated_assets} left out` : undefined], ['Approved by', rv?.by ?? UNKNOWN, rv ? dayOf(rv.at) : undefined]) : []}
          card={phone}
          note="Nothing more is needed on this line for this period."
          reference={reference}
        >
          <p className="st-foot">{millions(sc?.book_value_known)} net book value, approved.</p>
        </Receipt>
      }
    />
  );
}

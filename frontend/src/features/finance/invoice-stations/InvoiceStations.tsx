'use client';
/* eslint-disable no-restricted-syntax -- the boards draw the two ways to send as large radio cards and the file as a bordered card with its link, which the shared fields cannot draw */

// 14 Dec 2026 (F01 · Invoicing boards 1 to 5): the invoice line's work page, one station on screen at a time. Prepare: Chidi's
// filled-in invoice, each value with its reason, and the Finance Lead's "Approve invoice" (the factory's ten steps run behind it and
// read as one plain sentence, or as on hold with the reason and what to do). Send: from PSL Factory by email, or "I sent it myself"
// (pre-picked when email isn't set up). Paid: record a payment (part payments leave the balance), overdue in red with who was alerted.
// "Correct this invoice" (the More menu) opens the void-and-replace page. Which control is offered and why not is what the read says;
// sending, the press lock and error words are useWorkCommand's, and the only success is the re-read.
import { useRouter } from 'next/navigation';
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, buttonClass, Callout, FileUpload, formatDayTime, Icon, Tag, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, MoneyBox, RowInput, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import {
  ALL_IDS,
  contractLines,
  dayMonth,
  days,
  dueWords,
  IDS,
  initials,
  lastSent,
  longDay,
  naira,
  paidState,
  paymentHeld,
  PSL_TO_CONFIRM,
  sendHow,
  sendWords,
  sentHeld,
  shortDay,
  stageText,
  stationOf,
  STATIONS,
  today,
  type Invoice,
  type Readback,
  type Station,
} from './model';
import { useInvoiceView } from './view';
import { PAYMENTS_PATH } from '../payments/model';

import '@/features/stations/stations.css';
import './invoice-stations.css';

const LOCKED = 'Check the page before trying again.';
const PAY_HOW = [
  { value: 'Bank transfer', label: 'Bank transfer' },
  { value: 'Cheque', label: 'Cheque' },
  { value: 'Cash', label: 'Cash' },
];

const chidi = (title: ReactNode, working = false) => (
  <span className="sl-work__who">
    <AgentAvatar agent="chidi" size={32} working={working} />
    {title}
  </span>
);
const doc = (title: ReactNode) => (
  <span className="sl-work__who">
    <span className="inv-docmark" aria-hidden="true">
      <Icon name="doc" />
    </span>
    {title}
  </span>
);
const danger = (text: ReactNode) => <span className="inv-tag inv-tag--overdue">{text}</span>;

export function InvoiceStations({ readback: r, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const view = useInvoiceView();
  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(r);
  const references = useReference(referenceItems(r));

  const cmd = (id: string) => commands.find((c) => c.id === id);
  const locked = ALL_IDS.some((id) => send.lockedReason(id) !== null);
  const why = (c: CommandDescriptor, held: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? LOCKED : null) ?? held;
  const action = (c: CommandDescriptor | undefined, label: string, held: string | null, onClick: () => void, kind: PrimaryAction['kind'] = 'primary'): PrimaryAction | undefined =>
    c ? { label, kind, reason: why(c, held), busy: send.pending === c.id, busyLabel: 'Working…', disabled: send.busy, onClick } : undefined;

  const failure = send.notice?.kind === 'error' ? send.notice : null;
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  const common = { r, phone, reference: references.links };

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions inv">
        {failure && (
          <Callout kind="problem">
            <span role="alert">{failure.detail ?? failure.text}</span>
          </Callout>
        )}
        {view.correcting ? (
          <CorrectPage
            {...common}
            action={(reason) => {
              const pending = r.paid.correction.pending;
              const c = pending ? cmd(IDS.approveCorrection) : cmd(IDS.request);
              const label = r.paid.correction.can_approve ? 'Approve void and prepare replacement' : 'Ask the Finance Lead to approve';
              return action(c, label, pending ? null : reason.trim() === '' ? 'Write the reason first' : null, () =>
                void send.run(c!, pending ? {} : { reason: reason.trim() }).then((x) => x === 'sent' && view.setCorrecting(false)),
              );
            }}
            onBack={() => view.setCorrecting(false)}
          />
        ) : (
          <>
            {station === 'prepare' && (
              <PrepareStation
                {...common}
                approve={
                  // 14 Dec 2026: an approval request put together under rules or assignments that have since changed is rebuilt here
                  r.prepare.can_refresh
                    ? action(cmd(IDS.refresh), 'Put it together again', null, () => void send.run(cmd(IDS.refresh)!))
                    : action(cmd(IDS.approve), r.prepare.replacement ? 'Approve replacement' : 'Approve invoice', null, () => void send.run(cmd(IDS.approve)!))
                }
              />
            )}
            {station === 'send' && <SendStation {...common} send={send.run} cmdOf={cmd} action={action} />}
            {station === 'paid' && <PaidStation {...common} send={send.run} cmdOf={cmd} action={action} caseId={ctx.caseId} />}
          </>
        )}
        {references.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

type Common = { r: Readback; phone: boolean; reference: ReactNode };
type Act = (c: CommandDescriptor | undefined, label: string, held: string | null, onClick: () => void, kind?: PrimaryAction['kind']) => PrimaryAction | undefined;
type Run = (c: CommandDescriptor, inputs?: Record<string, unknown>) => Promise<string>;

function referenceItems(r: Readback) {
  const items = [];
  if (r.contract) {
    items.push({
      key: 'billing',
      label: 'Billing record',
      body: (
        <ul className="inv-list">
          {r.contract.stages.map((s) => (
            <li key={s.position} className="st-line">
              <span className="st-line__body">
                <strong>
                  {s.position}. {s.name} · {s.percent}%
                </strong>
                <span>
                  {naira(s.amount, s.currency)} · {s.invoice_reference ?? 'Not invoiced yet'} · {s.state.label}
                </span>
              </span>
            </li>
          ))}
        </ul>
      ),
    });
  }
  if (r.events.length > 0) items.push({ key: 'history', label: 'Invoice history', body: <Events r={r} /> });
  return items;
}

/** The receipt's contract block ("THE CONTRACT"): what is signed, invoiced, left and paid. */
function contractBlock(r: Readback, thisInvoice?: Invoice | null): ReceiptLine[] {
  const c = contractLines(r);
  if (!c) return [];
  return [
    { key: 'contract', label: <ReceiptLabel text="Contract" sub={c.contract.sub} />, value: c.contract.value },
    { key: 'invoiced', label: <ReceiptLabel text="Invoiced so far" sub={c.invoiced.sub} />, value: c.invoiced.value },
    ...(thisInvoice ? [{ key: 'this', label: <ReceiptLabel text="This invoice" sub={thisInvoice.stage?.name ?? undefined} />, value: naira(thisInvoice.amount, thisInvoice.currency) }] : []),
    { key: 'left', label: <ReceiptLabel text="Left to invoice" sub={c.left.sub} />, value: c.left.value },
    { key: 'paid', label: <ReceiptLabel text="Paid so far" sub={c.paid.sub} />, value: c.paid.value },
  ];
}

function ReceiptLabel({ text, sub }: { text: string; sub?: string }) {
  return (
    <span className="inv-rl">
      {text}
      {sub && <small>{sub}</small>}
    </span>
  );
}


function PdfButton({ inv, label = 'Download PDF' }: { inv: Invoice | null; label?: string }) {
  if (!inv?.pdf_url) return null;
  return (
    <a className={`${buttonClass('secondary')} inv-pdf`} href={inv.pdf_url} download>
      {label}
    </a>
  );
}

function FileCard({ inv, link }: { inv: Invoice; link: string }) {
  return (
    <span className="inv-file">
      <Icon name="doc" />
      <span className="inv-file__text">
        <strong>{inv.number ? `${inv.number}.pdf` : 'Invoice PDF'}</strong>
        <small>Invoice PDF · {inv.tax}</small>
      </span>
      {inv.pdf_url && (
        <a className="inv-file__link" href={inv.pdf_url} download>
          {link}
        </a>
      )}
    </span>
  );
}

// --- station 1: prepare ----------------------------------------------------------------------------------------------------------

function PrepareStation({ r, phone, reference, approve }: Common & { approve?: PrimaryAction }) {
  const p = r.prepare;
  const inv = r.invoice;
  const drafted = inv !== null && p.state !== 'drafting';
  const mine = p.can_approve;
  const badge =
    p.state === 'issued' || p.state === 'approved' ? <Tag tone="done">{p.approved ? `APPROVED BY ${p.approved.by.toUpperCase()}` : 'APPROVED'}</Tag> : p.state === 'held' ? <Tag tone="waiting">ON HOLD</Tag> : p.state === 'drafting' ? <Tag tone="agent">CHIDI IS WORKING</Tag> : <span className="inv-chip">Draft</span>;
  const title =
    p.state === 'drafting' ? chidi('Chidi is preparing the invoice', true) : p.state === 'held' ? chidi('The invoice is on hold') : p.replacement && p.state === 'ready' ? chidi('Chidi’s replacement invoice · check it') : p.state === 'ready' ? chidi(phone ? 'Chidi’s invoice' : 'Chidi’s invoice · check it, then approve') : chidi('Chidi’s invoice · approved');
  const lines: ReceiptLine[] = inv
    ? [
        { key: 'pay', label: <ReceiptLabel text="To pay" sub={`${inv.stage?.name ?? inv.line} · ${inv.tax}`} />, value: <strong className="inv-big">{naira(inv.amount, inv.currency)}</strong> },
        { key: 'due', label: <ReceiptLabel text="Due" sub={inv.stage ? 'or the day it’s issued, if later' : undefined} />, value: longDay(inv.due_date) },
      ]
    : [];
  const contract = contractBlock(r, inv);
  const client = inv?.client ?? 'the client';
  return (
    <StationLayout
      id="station-prepare"
      label="Prepare"
      title={title}
      badge={badge}
      work={
        <>
          {p.state === 'held' && p.held ? (
            <Callout kind="warning" announce={false} className="inv-callout">
              <strong>On hold.</strong> {p.held.reason} <strong>What to do:</strong> {p.held.todo}
            </Callout>
          ) : (
            p.doing && (
              <div className="inv-agent">
                <AgentAvatar agent="chidi" size={32} working />
                <p>{p.doing}</p>
              </div>
            )
          )}
          {drafted && inv && p.state === 'ready' && <ChidiNote r={r} inv={inv} />}
          {inv ? <InvoiceRows r={r} inv={inv} /> : <p className="inv-empty">The invoice will appear when Chidi finishes checking the billing records.</p>}
          <p className="st-foot">Finance reviews and issues the invoice here. The next step lets you send a copy to {client} or record a delivery.</p>
        </>
      }
      receipt={
        <Receipt
          title="Invoice · updates as you change"
          card={phone}
          lead={
            inv && (
              <div className="inv-receipt-lead">
                <span className="sl-label">What {client} will get</span>
                <PdfButton inv={inv} />
              </div>
            )
          }
          lines={[...lines, ...contract]}
          summary={inv ? { label: 'To pay', value: naira(inv.amount, inv.currency), side: inv.tax } : undefined}
          action={p.state === 'issued' || p.state === 'approved' ? undefined : approve}
          note={
            p.state === 'issued'
              ? `Approved${p.approved ? ` by ${p.approved.by}, ${formatDayTime(p.approved.at)}` : ''}. Its number is ${inv?.number ?? 'given on issue'}.`
              : p.can_refresh
                ? 'Chidi puts the approval request together again under the current rules, then you approve it here. Nothing is approved or sent by this.'
                : mine
                  ? 'Approval records your name and the time. The invoice gets its number when issued. Client delivery is a separate step.'
                  : p.state === 'approved'
                    ? p.doing || 'Approval recorded. Check the invoice status before issuing it.'
                    : `The Finance Lead${r.finance_lead ? `, ${r.finance_lead},` : ''} approves the invoice. Its number is assigned on issue.`
          }
          reference={reference}
        >
          {inv && (
            <div className="inv-confirm">
              <span className="sl-label">{PSL_TO_CONFIRM} · 1</span>
              <p>
                <strong>Bank details for payment instructions.</strong> They print as {PSL_TO_CONFIRM} until PSL sets them in Setup · Finance rules.
              </p>
            </div>
          )}
        </Receipt>
      }
    />
  );
}

function ChidiNote({ r, inv }: { r: Readback; inv: Invoice }) {
  const m = inv.milestone;
  return (
    <div className="inv-agent">
      <AgentAvatar agent="chidi" size={32} />
      <p>
        {r.prepare.replacement ? (
          <>
            <strong>This replaces {inv.replaces ?? 'the voided invoice'}.</strong> Chidi filled it in again from the signed SOW for the same stage. Check it, then approve.
          </>
        ) : m ? (
          <>
            <strong>
              {m.completed_by} completed {m.name} on {formatDayTime(m.completed_at)}.
            </strong>{' '}
            Finance was alerted at once, and Chidi filled this invoice in from the signed SOW and the plan. Check it, then approve.
          </>
        ) : !inv.stage ? (
          <>
            <strong>{inv.billing?.amounts.basis==='itemised' ? 'Check usage and rates.' : 'Check the billing record.'}</strong>{' '}
            {inv.why.amount}
          </>
        ) : (
          <>
            <strong>{inv.stage?.name ?? 'This stage'} is billed on signing.</strong> Chidi filled this invoice in from the signed SOW. Check it, then approve.
          </>
        )}
      </p>
    </div>
  );
}

function InvoiceRows({ r, inv }: { r: Readback; inv: Invoice }) {
  const w = inv.why;
  const c = r.contract?.record;
  return (
    <>
      <ColHead title="Bill to" note={inv.stage ? 'From the signed SOW' : 'From the billing record'} />
      <FieldRow label="Client" why={w.client}>
        <RowText label="Client">{inv.client ?? 'Not recorded'}</RowText>
      </FieldRow>
      <FieldRow label="Contact" why={w.contact}>
        <RowText label="Contact">
          {inv.contact ? (
            <>
              <strong>{[inv.contact.name, inv.contact.role].filter(Boolean).join(' · ')}</strong> <small className="inv-aside">Billing contact</small>
            </>
          ) : (
            'No billing contact on file'
          )}
        </RowText>
      </FieldRow>
      <ColHead title="What it’s for" note={inv.stage ? 'From the billing record and the plan' : inv.contract ?? undefined} />
      {inv.stage && <FieldRow label="Stage" why={w.stage}>
        <RowText label="Stage">
          {inv.stage ? (
            <>
              <strong>{inv.stage.name}</strong> <span className="inv-chip">{inv.stage.percent}% of the fee</span>
            </>
          ) : (
            'Not recorded'
          )}
        </RowText>
      </FieldRow>}
      {!!inv.billing?.charges.length && <FieldRow label="Usage and rates" why={w.amount}>
        <RowText label="Usage and rates">
          <span className="inv-stack">{inv.billing.charges.map((charge,i)=>
            <span key={i}>{charge.period} · {charge.quantity} {charge.unit} × {charge.rate} · {naira(charge.total,inv.currency)} including tax</span>)}</span>
        </RowText>
      </FieldRow>}
      {inv.billing?.check && <details>
        <summary>How Chidi checked this bill</summary>
        {inv.billing.check.steps.map((s,i)=><p key={i}>{s.assessment}</p>)}
        {inv.billing.check.findings.map((f,i)=><p key={i}><strong>{f.issue}</strong> · {f.evidence}</p>)}
      </details>}
      {(inv.milestone || w.milestone) && (
        <FieldRow label="Milestone" why={w.milestone}>
          <RowText label="Milestone">
            {inv.milestone ? (
              <span className="inv-stack">
                <strong>{inv.milestone.name}</strong>
                <span className="inv-ok">
                  Completed {longDay(inv.milestone.completed_at)}, {formatDayTime(inv.milestone.completed_at).slice(-5)} by {inv.milestone.completed_by}
                </span>
                {inv.milestone.proof && <span>Proof: {inv.milestone.proof}</span>}
              </span>
            ) : (
              'Billed on signing; no milestone'
            )}
          </RowText>
        </FieldRow>
      )}
      <FieldRow label="Line on the invoice" why={w.line}>
        <RowText label="Line on the invoice">{inv.line}</RowText>
      </FieldRow>
      <ColHead title="Amount and due date" note={`1 ${PSL_TO_CONFIRM}`} />
      <FieldRow label="Amount" why={w.amount}>
        <RowText label="Amount">
          <span className="inv-money">{naira(inv.amount, inv.currency)}</span>
          {inv.stage && c && (
            <small className="inv-aside">
              {' '}
              {inv.stage.percent}% of the signed SOW’s {naira(c.contract, c.currency)}
            </small>
          )}
        </RowText>
      </FieldRow>
      <FieldRow label="Tax">
        <RowText label="Tax">
          <strong>{inv.tax}</strong>{inv.stage && <small className="inv-aside"> No tax is added to the amount.</small>}
          {inv.billing?.amounts.net && !inv.stage && <small className="inv-aside"> Before tax · {naira(inv.billing.amounts.net,inv.currency)}</small>}
        </RowText>
      </FieldRow>
      <FieldRow label="Due date" why={w.due}>
        <RowText label="Due date">
          <strong>{longDay(inv.due_date)}</strong>{inv.stage && <small className="inv-aside"> or the day it’s issued, if later</small>}
        </RowText>
      </FieldRow>
      <FieldRow label="Invoice number" why={w.number}>
        <RowText label="Invoice number">
          <span className="inv-stack">
            <strong>{inv.number ?? 'Draft · number assigned on issue'}</strong>
            <span>{inv.replaces ? `Replaces ${inv.replaces}.` : 'The number is the next one in PSL’s running order.'}</span>
          </span>
        </RowText>
      </FieldRow>
      <FieldRow label="Payment instructions" why={w.payment_instructions}>
        <RowText label="Payment instructions">
          <span className="st-note">{PSL_TO_CONFIRM}</span> <small className="inv-aside">PSL’s bank details for client payments aren’t set yet.</small>
        </RowText>
      </FieldRow>
      <FieldRow label="To pay">
        <RowText label="To pay">
          <span className="inv-money">{naira(inv.amount, inv.currency)}</span> <small className="inv-aside">{inv.tax}.</small>
        </RowText>
      </FieldRow>
    </>
  );
}

// --- station 2: send -------------------------------------------------------------------------------------------------------------

function SendStation({ r, phone, reference, send, cmdOf, action }: Common & { send: Run; cmdOf: (id: string) => CommandDescriptor | undefined; action: Act }) {
  const s = r.send;
  const inv = r.invoice;
  const emailable = s.email.set_up && s.email.to !== null;
  const [mode, setMode] = useState<'email' | 'self'>(emailable && s.can_email ? 'email' : 'self');
  const [how, setHow] = useState(s.how.some((h) => h.value === 'email') ? 'email' : (s.how[0]?.value ?? 'other'));
  const [to, setTo] = useState(s.email.to?.name ?? inv?.contact?.name ?? '');
  const [on, setOn] = useState(today());
  const [where, setWhere] = useState('');
  const sent = lastSent(r);
  const client = inv?.client ?? 'the client';
  const due = inv?.due_date ? shortDay(inv.due_date) : null;
  const email = cmdOf(IDS.email);
  const record = cmdOf(IDS.sent);
  const primary =
    mode === 'email'
      ? action(email, sent ? 'Send a copy' : 'Send invoice', null, () => void send(email!))
      : action(record, 'Record as sent', sentHeld({ to, on }), () => void send(record!, { how, sent_to: to.trim(), sent_on: on, ...(where.trim() ? { address: where.trim() } : {}) }).then((x) => x === 'sent' && setWhere('')));
  const lines: ReceiptLine[] = inv
    ? [
        { key: 'invoice', label: <ReceiptLabel text="Invoice" sub={stageText(inv)} />, value: inv.number ?? 'Draft' },
        { key: 'amount', label: 'Amount', value: naira(inv.amount, inv.currency) },
        { key: 'to', label: <ReceiptLabel text="Goes to" sub="Billing contact" />, value: s.email.to?.name ?? inv.contact?.name ?? 'Not recorded' },
        ...(r.prepare.approved ? [{ key: 'approved', label: <ReceiptLabel text="Approved" sub={`by ${r.prepare.approved.by}, Finance Lead`} />, value: formatDayTime(r.prepare.approved.at) }] : []),
        { key: 'due', label: <ReceiptLabel text="Due" sub={dueWords(inv)} />, value: <strong className="inv-big">{due ?? 'Not recorded'}</strong> },
      ]
    : [];
  return (
    <StationLayout
      id="station-send"
      label="Send"
      title={doc(sent ? 'Sent · send a copy or record another send' : 'Send the invoice · approved')}
      badge={r.prepare.approved ? <Tag tone="done">APPROVED BY {r.prepare.approved.by.toUpperCase()}</Tag> : undefined}
      work={
        <>
          <ColHead title={`How it reaches ${client}`} note={s.email.set_up ? 'Choose one' : 'Email not available'} />
          <div className="inv-ways" role="radiogroup" aria-label={`How it reaches ${client}`}>
            <button type="button" role="radio" aria-checked={mode === 'email'} disabled={!emailable} aria-describedby={!emailable ? 'inv-email-off' : undefined} className="inv-way" onClick={() => setMode('email')}>
              <i aria-hidden="true" />
              <span>
                <strong>Send it from PSL Factory</strong>
                <small id="inv-email-off">{emailable ? `By email to ${s.email.to!.name}, with the PDF attached` : (s.email_reason ?? 'Email sending isn’t set up yet.')} </small>
              </span>
            </button>
            <button type="button" role="radio" aria-checked={mode === 'self'} className="inv-way" onClick={() => setMode('self')}>
              <i aria-hidden="true" />
              <span>
                <strong>I sent it myself</strong>
                <small>Record how, to whom and when it went</small>
              </span>
            </button>
          </div>
          {mode === 'email' && s.email.to ? (
            <>
              <div className="inv-strip">
                <span>
                  <strong>The email</strong> Chidi drafted it.
                </span>
                <Tag tone="agent">CHIDI DRAFTED</Tag>
              </div>
              <FieldRow label="To" why={inv?.why.contact}>
                <RowText label="To">
                  {s.email.to.name} · {s.email.to.email} <span className="st-note">Client</span>
                </RowText>
              </FieldRow>
              <FieldRow label="Subject">
                <RowText label="Subject">{s.email.subject}</RowText>
              </FieldRow>
              <FieldRow label="Note">
                <RowText label="Note">
                  <span className="inv-pre">{s.email.note}</span>
                </RowText>
              </FieldRow>
              {inv && (
                <FieldRow label="Attached">
                  <FileCard inv={inv} link="Open" />
                </FieldRow>
              )}
              <ColHead title="If you sent it yourself" note="Record it instead" />
              <p className="inv-para">
                Pick <strong>I sent it myself</strong> if the invoice already went out another way. You record how it went, to whom and the date. Nothing to upload.
              </p>
            </>
          ) : (
            <>
              <div className="inv-strip">
                <span>
                  <strong>Record how you sent it</strong> Do this after you send it. Nothing is sent from here.
                </span>
                <span className="sl-label">Nothing goes out from here</span>
              </div>
              {inv && (
                <FieldRow label="The invoice">
                  <FileCard inv={inv} link="Download" />
                </FieldRow>
              )}
              <FieldRow label="How it went">
                <ChoiceGroup label="How it went" choices={s.how} value={how} onChange={setHow} />
              </FieldRow>
              <FieldRow label="Sent to">
                <RowInput label="Sent to" value={to} onChange={setTo} maxLength={160} />
                {!phone && <small className="inv-aside">Use the name of the person who received it.</small>}
              </FieldRow>
              <FieldRow label="Sent on">
                <RowInput label="Sent on" type="date" value={on} onChange={setOn} />
                {!phone && <small className="inv-aside">Today, unless you pick another day</small>}
              </FieldRow>
              <FieldRow label="Where it went (optional)">
                <RowInput label="Where it went (optional)" value={where} onChange={setWhere} maxLength={300} />
              </FieldRow>
              <ColHead title="What happens when you record it" note={`Nothing goes to ${client}`} />
              <p className="inv-para">
                The invoice reads <strong>Sent{due ? ` · due ${due}` : ''}</strong>, with how, to whom and when.
                {!s.email.set_up && (
                  <>
                    {' '}
                    Once email sending is set up in Setup, <strong>Send it from PSL Factory</strong> becomes available here.
                  </>
                )}
              </p>
            </>
          )}
          {s.sends.length > 0 && (
            <>
              <ColHead title="Sends recorded" note={`${s.sends.length}`} />
              <ul className="inv-list">
                {s.sends.map((row) => (
                  <li key={row.id} className="st-line">
                    <span className={row.status === 'sent' ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">
                      {row.status === 'sent' ? '✓' : '!'}
                    </span>
                    <span className="st-line__body">
                      <strong>{sendWords(row)}</strong>
                      <span>
                        {row.status_label} · by {row.by}
                        {row.note ? ` · ${row.note}` : ''}
                      </span>
                    </span>
                    <span className="st-line__when">{dayMonth(row.sent_on)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="st-foot">The send is recorded with the time and who it went to. A re-send later is a copy of the same invoice, with the same number.</p>
        </>
      }
      receipt={
        <Receipt
          title="Send · updates as you change"
          card={phone}
          lead={
            inv && (
              <div className="inv-receipt-lead">
                <span className="sl-label">The invoice</span>
                <PdfButton inv={inv} />
              </div>
            )
          }
          lines={lines}
          action={primary}
          summary={inv ? { label: 'Amount', value: naira(inv.amount, inv.currency), side: due ? `due ${due}` : undefined } : undefined}
          note={
            mode === 'email'
              ? `Emails ${s.email.to?.name ?? 'the client contact'} with the PDF and records you, the time and who it went to. It then reads Sent${due ? ` · due ${due}` : ''}.`
              : `Records you, how it went, to whom and when. The invoice then reads Sent${due ? ` · due ${due}` : ''}.`
          }
          reference={reference}
        >
          {due && (
            <div className="inv-after">
              <span className="sl-label">After you {mode === 'email' ? 'send' : 'record it'}, it reads</span>
              <span className="st-note">Sent · due {due}</span>
            </div>
          )}
        </Receipt>
      }
    />
  );
}

// --- station 3: paid -------------------------------------------------------------------------------------------------------------

function PaidStation({ r, phone, reference, send, cmdOf, action, caseId }: Common & { send: Run; cmdOf: (id: string) => CommandDescriptor | undefined; action: Act; caseId: string }) {
  const router = useRouter();
  const inv = r.invoice;
  const state = r.paid.state;
  const shown = paidState(r);
  const payments = r.paid.payments;
  const [recording, setRecording] = useState(false);
  const [amount, setAmount] = useState('');
  const [receivedOn, setReceivedOn] = useState(today());
  const [how, setHow] = useState('Bank transfer');
  const [bankRef, setBankRef] = useState('');
  const [proof, setProof] = useState<File | null>(null);
  const record = cmdOf(IDS.payment);
  const client = inv?.client ?? 'The client';
  const owed = state?.owed ?? null;
  const daysLate = state?.days_overdue ?? 0;
  const lastPayment = payments[payments.length - 1] ?? null;
  const sent = lastSent(r);
  const submit = action(
    record,
    'Record payment',
    paymentHeld({ amount, receivedOn, how, reference: bankRef }),
    () =>
      void send(record!, { amount: amount.replace(/,/g, '').trim(), received_on: receivedOn, how, bank_reference: bankRef.trim(), proof }).then((x) => {
        if (x !== 'sent') return;
        setRecording(false);
        setAmount('');
        setBankRef('');
        setProof(null);
      }),
  );
  const open = action(record, payments.length > 0 ? 'Record another payment' : 'Mark as paid', null, () => setRecording(true));
  // the reminder flow that exists today (its own page and permissions); the boards' "Draft a reminder"
  const remind: PrimaryAction | null =
    inv?.issue_id && shown.overdue ? { label: shown.kind === 'part_paid' ? 'Draft a reminder for the balance' : 'Draft a reminder', kind: 'secondary', reason: null, onClick: () => router.push(`/finance/payments/${encodeURIComponent(caseId)}/invoices/${inv.issue_id}/reminder`) } : null;

  if (!inv || !state) {
    return (
      <StationLayout
        id="station-paid"
        label="Paid"
        title={doc('Paid · not yet')}
        work={<p className="inv-empty">Payments are recorded here once the invoice is approved and sent.</p>}
        receipt={<Receipt title="Invoice · not sent yet" card={phone} lines={contractBlock(r, inv)} note="Nothing to record yet." reference={reference} />}
      />
    );
  }

  const title =
    shown.kind === 'paid'
      ? doc(`Paid in full · ${client} paid ${inv.stage?.name ?? 'this invoice'}`)
      : shown.kind === 'part_paid'
        ? doc(`Part-paid · ${client} has paid part of ${inv.stage?.name ?? 'this invoice'}`)
        : shown.kind === 'voided'
          ? doc(`Voided${r.paid.correction.replaced_by ? ` · replaced by ${r.paid.correction.replaced_by}` : ''}`)
          : shown.kind === 'unknown'
            ? doc('Check the payment records')
            : doc(`${sent ? 'Sent, not paid' : 'Issued · awaiting payment'}${inv.due_date ? ` · due ${shortDay(inv.due_date)}` : ''}`);
  const badge =
    shown.kind === 'paid' ? (
      <Tag tone="done">{r.texts.paid ?? 'Paid in full'}</Tag>
    ) : shown.kind === 'part_paid' ? (
      shown.overdue ? danger(`Part-paid · ${naira(owed, inv.currency)} still owed`) : <Tag tone="waiting">Part-paid · {naira(owed, inv.currency)} still owed</Tag>
    ) : shown.kind === 'overdue' ? (
      danger(`Overdue · ${days(daysLate)}`)
    ) : shown.kind === 'voided' ? (
      <Tag tone="neutral">Voided</Tag>
    ) : (
      <Tag tone="waiting">{state.label}</Tag>
    );

  const contract = contractBlock(r);
  const receiptLines: ReceiptLine[] =
    shown.kind === 'overdue'
      ? [
          { key: 'overdue', label: <ReceiptLabel text="Overdue" sub={`Due ${shortDay(inv.due_date)}.${r.paid.alerted_on ? ` Finance was alerted on ${shortDay(r.paid.alerted_on)}.` : ''}`} />, value: <strong className="inv-big inv-red">{days(daysLate)}</strong> },
          { key: 'owed', label: <ReceiptLabel text="Still owed" sub="Nothing recorded as received" />, value: naira(owed, inv.currency) },
          ...(sent ? [{ key: 'sent', label: <ReceiptLabel text="Sent" sub={sendHow(sent)} />, value: shortDay(sent.sent_on) }] : []),
          ...contract,
        ]
      : [
          { key: 'invoice', label: <ReceiptLabel text="Invoice" sub={`${inv.number ?? 'Draft'} · ${inv.stage?.name ?? ''}`} />, value: naira(inv.amount, inv.currency) },
          { key: 'received', label: <ReceiptLabel text="Received" sub={lastPayment ? `${shortDay(lastPayment.received_on)} · ${(lastPayment.how ?? '').toLowerCase()}` : 'Nothing recorded yet'} />, value: naira(state.paid ?? '0', inv.currency) },
          {
            key: 'owed',
            label: <ReceiptLabel text="Still owed" sub={shown.kind === 'paid' ? 'Received matches the invoice' : inv.due_date ? `Due ${shortDay(inv.due_date)}` : undefined} />,
            value: (
              <>
                {shown.overdue && danger(days(daysLate))} {naira(owed, inv.currency)}
              </>
            ),
          },
          ...(payments.length > 0 && shown.kind !== 'paid' ? [{ key: 'payments', label: <ReceiptLabel text="Payments" sub="Record each one as it arrives" />, value: `${payments.length} so far` }] : []),
          ...contract,
        ];
  const banner =
    shown.kind === 'paid' ? (
      <p className="inv-banner inv-banner--done">{r.texts.paid ?? 'Paid in full'}. Nothing is owed on this invoice.</p>
    ) : shown.kind === 'part_paid' ? (
      <p className={shown.overdue ? 'inv-banner inv-banner--red' : 'inv-banner'}>
        Part-paid. {naira(owed, inv.currency)} is still owed{shown.overdue ? ' and past due' : ''}.
      </p>
    ) : null;

  const receiptTitle = shown.kind === 'paid' ? 'Invoice · paid in full' : shown.kind === 'part_paid' ? 'Invoice · part-paid' :
    shown.kind === 'overdue' ? 'Invoice · overdue' : shown.kind === 'voided' ? 'Invoice · voided' :
      shown.kind === 'unknown' ? 'Invoice · check payments' : sent ? 'Invoice · sent' : 'Invoice · issued';
  const primary: PrimaryAction | undefined =
    shown.kind === 'paid' || shown.kind === 'voided'
      ? { label: 'Back to invoices', reason: null, onClick: () => router.push(PAYMENTS_PATH) }
      : recording
        ? submit
        : r.paid.can_record
          ? open
          : open && { ...open, reason: r.paid.record_reason };
  return (
    <StationLayout
      id="station-paid"
      label="Paid"
      title={title}
      badge={badge}
      work={
        <>
          {recording ? (
            <>
              <ColHead title="Record a payment" note="Finance records every payment" />
              <FieldRow label="Amount received">
                <MoneyBox label="Amount received" value={amount} onChange={setAmount} />
                {!phone && <small className="inv-aside">Still owed {naira(owed, inv.currency)}. Less is recorded as Part-paid.</small>}
              </FieldRow>
              <FieldRow label="Date received">
                <RowInput label="Date received" type="date" value={receivedOn} onChange={setReceivedOn} />
              </FieldRow>
              <FieldRow label="How it was paid">
                <ChoiceGroup label="How it was paid" choices={PAY_HOW} value={how} onChange={setHow} />
              </FieldRow>
              <FieldRow label="Bank reference">
                <RowInput label="Bank reference" value={bankRef} onChange={setBankRef} maxLength={100} />
                {!phone && <small className="inv-aside">As it appears on PSL’s bank statement</small>}
              </FieldRow>
              <FieldRow label="Client’s payment advice">
                <FileUpload
                  label="Client’s payment advice (optional)"
                  hideLabel
                  state={proof ? { status: 'uploaded', name: proof.name, size: proof.size } : { status: 'empty' }}
                  onFile={setProof}
                  onRemove={() => setProof(null)}
                  hint="Optional. Outside proof from the client; not needed to mark it paid."
                />
              </FieldRow>
              <p className="st-foot">
                A payment above what is still owed is refused: {PSL_TO_CONFIRM} what happens to an overpayment.
              </p>
            </>
          ) : (
            <>
              {sent && (shown.kind === 'sent' || shown.kind === 'overdue') && <SentRows r={r} inv={inv} />}
              {!sent && shown.kind === 'issued' && <p>{state.detail}</p>}
              {payments.length > 0 && <Payments r={r} inv={inv} single={shown.kind === 'paid' && payments.length === 1} />}
              {shown.kind === 'part_paid' && (
                <>
                  <ColHead title="Next" note="Finance" />
                  <p className="inv-para">
                    <strong>Record another payment when the next one arrives.</strong> The invoice stays open until the payments add up to {naira(inv.amount, inv.currency)}. Until then {naira(owed, inv.currency)} is still owed
                    {shown.overdue ? ', and shown red because it is past due' : ''}.
                  </p>
                </>
              )}
              {shown.overdue && r.paid.alerted.length > 0 && (
                <>
                  <ColHead title="Who has been told" note="The day after it was due" />
                  <ul className="inv-list">
                    {r.paid.alerted.map((p) => (
                      <li key={p.name} className="st-line">
                        <span className="inv-initials" aria-hidden="true">
                          {initials(p.name)}
                        </span>
                        <span className="st-line__body">
                          <strong>
                            {p.name}
                            {p.role ? ` · ${p.role}` : ''}
                          </strong>
                          <span>
                            Alerted: “{inv.number} for {naira(inv.amount, inv.currency)} was due {shortDay(inv.due_date)} and isn’t marked paid.”
                          </span>
                        </span>
                        <span className="st-line__when">{r.paid.alerted_on ? shortDay(r.paid.alerted_on).toUpperCase() : ''}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {(shown.kind === 'paid' || shown.kind === 'part_paid' || shown.kind === 'voided') && (
                <>
                  <ColHead title="Invoice receipt" note={inv.number ?? undefined} />
                  <Events r={r} />
                </>
              )}
              <p className="st-foot">
                {shown.kind === 'paid'
                  ? 'Nothing is left to do on this invoice. A correction to the payment gets its own record; this one stays in History.'
                  : shown.kind === 'part_paid'
                    ? 'A part payment never closes the invoice or clears what is owed. Each payment stays in History with who recorded it.'
                    : shown.kind === 'voided'
                      ? 'A voided invoice stays in History with the reason, who approved it and when.'
                      : shown.overdue
                        ? 'Finance can follow up on the outstanding balance.'
                        : sent ? 'Record the payment when the funds have arrived.' : 'Check delivery before following up with the client.'}
              </p>
            </>
          )}
        </>
      }
      receipt={
        <Receipt
          title={receiptTitle}
          card={phone}
          lead={banner}
          lines={receiptLines}
          action={primary}
          summary={{ label: 'Still owed', value: naira(owed, inv.currency), side: shown.overdue ? days(daysLate) : undefined }}
          note={
            shown.kind === 'paid'
              ? 'Nothing more to record on this invoice. It stays in History with this receipt.'
              : recording
                ? 'Records you, the amount, the date and how it was paid. Part payments leave the balance owed.'
                : payments.length > 0
                  ? 'Record another payment adds the amount, date and how. The invoice stays open until the payments add up to it.'
                  : 'Mark as paid records what came in, when and how. Part payments are allowed and leave the balance owed.'
          }
          back={
            recording ? (
              <Button kind="link" onClick={() => setRecording(false)}>
                Back to the invoice
              </Button>
            ) : undefined
          }
          more={remind && !recording ? [remind] : undefined}
          reference={reference}
        />
      }
    />
  );
}

function SentRows({ r, inv }: { r: Readback; inv: Invoice }) {
  const state = r.paid.state!;
  const sent = lastSent(r);
  return (
    <>
      <ColHead title="The invoice" note={[inv.number, sent ? `Sent ${dayMonth(sent.sent_on)}` : null].filter(Boolean).join(' · ').toUpperCase()} />
      <FieldRow label="What it’s for">
        <RowText label="What it’s for">
          <span className="inv-stack">
            <strong>{stageText(inv)}</strong>
            {inv.milestone && (
              <span>
                Milestone completed {shortDay(inv.milestone.completed_at)} by {inv.milestone.completed_by}
              </span>
            )}
          </span>
        </RowText>
      </FieldRow>
      <FieldRow label="Amount">
        <RowText label="Amount">
          <span className="inv-money">{naira(inv.amount, inv.currency)}</span>
        </RowText>
      </FieldRow>
      {sent && (
        <FieldRow label="Sent">
          <RowText label="Sent">
            <span className="inv-stack">
              <strong>{longDay(sent.sent_on)}</strong>
              <span>
                {sendHow(sent)} · recorded by {sent.by}
              </span>
            </span>
          </RowText>
        </FieldRow>
      )}
      <FieldRow label="Due" why={inv.why.due}>
        <RowText label="Due">
          <span className="inv-stack">
            <span>
              <strong>{longDay(inv.due_date)}</strong> {state.code === 'overdue' && state.days_overdue !== null && danger(`Overdue · ${days(state.days_overdue)}`)}
            </span>
            <span>{dueWords(inv)}</span>
          </span>
        </RowText>
      </FieldRow>
      <FieldRow label="Received">
        <RowText label="Received">
          <strong>{state.paid && Number(state.paid) > 0 ? naira(state.paid, inv.currency) : 'Nothing recorded yet'}</strong>
        </RowText>
      </FieldRow>
    </>
  );
}

function Payments({ r, inv, single }: { r: Readback; inv: Invoice; single: boolean }) {
  const payments = r.paid.payments;
  const state = r.paid.state!;
  if (single) {
    const p = payments[0];
    return (
      <>
        <ColHead title="The payment" note={`Recorded by ${p.recorded_by} · ${formatDayTime(p.recorded_at)}`.toUpperCase()} />
        <FieldRow label="Amount received">
          <RowText label="Amount received">
            <span className="inv-money">{naira(p.amount, p.currency)}</span> <span className="st-note inv-note--done">Paid in full</span>
          </RowText>
        </FieldRow>
        <FieldRow label="Date received">
          <RowText label="Date received">{longDay(p.received_on)}</RowText>
        </FieldRow>
        <FieldRow label="How it was paid">
          <RowText label="How it was paid">{p.how ?? 'Not recorded'}</RowText>
        </FieldRow>
        <FieldRow label="Bank reference">
          <RowText label="Bank reference">
            <span className="inv-stack">
              <span className="inv-mono">{p.reference ?? 'Not recorded'}</span>
              <span>As it appears on PSL’s bank statement</span>
            </span>
          </RowText>
        </FieldRow>
        <FieldRow label="Client’s payment advice">
          <RowText label="Client’s payment advice">
            {p.proof ? (
              <a href={p.proof.url} className="inv-file__link">
                {p.proof.name}
              </a>
            ) : (
              'None attached · optional'
            )}
          </RowText>
        </FieldRow>
      </>
    );
  }
  return (
    <>
      <ColHead title="Payments recorded so far" note="Finance records every payment" />
      <table className="inv-payments">
        <thead>
          <tr>
            <th scope="col">Date received</th>
            <th scope="col">Amount</th>
            <th scope="col">How</th>
            <th scope="col">Bank reference</th>
            <th scope="col">Recorded by</th>
          </tr>
        </thead>
        <tbody>
          {payments.map((p) => (
            <tr key={p.id}>
              <td>
                <strong>{longDay(p.received_on)}</strong>
              </td>
              <td className="inv-mono">{naira(p.amount, p.currency)}</td>
              <td>{p.how ?? 'Not recorded'}</td>
              <td className="inv-mono">
                {p.reference ?? 'Not recorded'}
                {p.proof && (
                  <>
                    {' '}
                    <a href={p.proof.url} className="inv-file__link">
                      Proof
                    </a>
                  </>
                )}
              </td>
              <td>
                {p.recorded_by} · {formatDayTime(p.recorded_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="inv-total">
        <strong>Received so far</strong>
        <span className="inv-mono">{naira(state.paid, inv.currency)}</span>
        <small>
          {payments.length} payment{payments.length === 1 ? '' : 's'} · invoice is {naira(inv.amount, inv.currency)}
        </small>
      </div>
      {state.code !== 'paid' && (
        <div className="inv-total">
          <strong>Still owed</strong>
          <span className="inv-mono">{naira(state.owed, inv.currency)}</span>
          <small>
            {state.code === 'overdue' && state.days_overdue !== null && danger(`Overdue · ${days(state.days_overdue)}`)} {inv.due_date ? `Due ${shortDay(inv.due_date)}.` : ''}
            {state.code === 'overdue' ? ' The balance stays red until it is paid.' : ''}
          </small>
        </div>
      )}
    </>
  );
}

function Events({ r }: { r: Readback }) {
  return (
    <ul className="inv-list">
      {r.events.map((e) => (
        <li key={e.key} className="st-line">
          <span className={e.tone === 'alert' ? 'st-line__mark inv-mark--alert' : 'st-line__mark'} aria-hidden="true">
            {e.tone === 'alert' ? '!' : '✓'}
          </span>
          <span className="st-line__body">
            <strong>{e.label}</strong>
            <span>{e.detail}</span>
          </span>
          <span className="st-line__when">{e.at ? formatDayTime(e.at) : e.on ? dayMonth(e.on).toUpperCase() : ''}</span>
        </li>
      ))}
    </ul>
  );
}

// --- the correction page (board 5): void and replace ----------------------------------------------------------------------------

function CorrectPage({ r, phone, reference, action, onBack }: Common & { action: (reason: string) => PrimaryAction | undefined; onBack: () => void }) {
  const inv = r.invoice;
  const c = r.paid.correction;
  const [reason, setReason] = useState('');
  const pending = c.pending;
  const approver = c.can_approve;
  const state = r.paid.state;
  const sent = lastSent(r);
  const lead = r.finance_lead ?? 'The Finance Lead';
  const client = inv?.client ?? 'The client';
  const press = action(reason);
  const lines: ReceiptLine[] = inv
    ? [
        { key: 'voided', label: <ReceiptLabel text="Voided" sub="Stays in History" />, value: inv.number ?? 'Draft' },
        { key: 'replaces', label: <ReceiptLabel text="Replaces it" sub="Names the one it replaces" />, value: 'Next number' },
        { key: 'owed', label: <ReceiptLabel text="Still owed" sub="Carries over to the replacement" />, value: naira(state?.owed ?? inv.amount, inv.currency) },
        { key: 'sees', label: <ReceiptLabel text={`${client} sees`} sub="Until the replacement is sent" />, value: 'Nothing yet' },
        { key: 'next', label: <ReceiptLabel text="Next" sub="You approve the void now. The replacement comes back to Prepare to approve and send." />, value: <strong className="inv-big">Approve</strong> },
      ]
    : [];
  return (
    <StationLayout
      id="station-correct"
      label="Correct this invoice"
      title={doc('Correct this invoice')}
      badge={<span className="sl-label inv-quiet">Nothing changes until you approve</span>}
      work={
        inv ? (
          <>
            <ColHead title="The invoice being corrected" note={[inv.number, sent ? `Sent ${dayMonth(sent.sent_on)}` : null].filter(Boolean).join(' · ').toUpperCase()} />
            <FieldRow label="Invoice">
              <RowText label="Invoice">
                <span className="inv-stack">
                  <span>
                    <strong>{inv.number}</strong> {state?.code === 'overdue' && state.days_overdue !== null && danger(`Overdue · ${days(state.days_overdue)}`)}
                  </span>
                  <span>
                    {stageText(inv)} · due {shortDay(inv.due_date)}
                  </span>
                </span>
              </RowText>
            </FieldRow>
            <FieldRow label="Amount">
              <RowText label="Amount">
                <span className="inv-money">{naira(inv.amount, inv.currency)}</span>
              </RowText>
            </FieldRow>
            {sent && (
              <FieldRow label="Sent">
                <RowText label="Sent">
                  <span className="inv-stack">
                    <strong>{longDay(sent.sent_on)}</strong>
                    <span>{sendHow(sent)}</span>
                  </span>
                </RowText>
              </FieldRow>
            )}
            <ColHead title="Why it’s being corrected" note="Required · kept with the voided invoice and the replacement" />
            {pending ? (
              <FieldRow label="Reason">
                <RowText label="Reason">
                  <span className="inv-stack">
                    <span>{pending.reason}</span>
                    <span>
                      Asked by {pending.by}, {formatDayTime(pending.at)}
                    </span>
                  </span>
                </RowText>
              </FieldRow>
            ) : (
              <FieldRow label="Reason">
                <textarea className="psl-input inv-area" aria-label="Reason" maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
              </FieldRow>
            )}
            <ColHead title="What happens" note="In this order" />
            <ol className="inv-steps">
              <li>
                <strong>{inv.number} is voided and stays in history</strong>
                <span>It is not deleted. It shows as Voided, with the reason, who approved and when.</span>
              </li>
              <li>
                <strong>Chidi prepares a replacement with the next number</strong>
                <span>The replacement names the one it replaces. The {naira(state?.owed ?? inv.amount, inv.currency)} still owed carries over to it; voiding does not clear what {client} owes.</span>
              </li>
              <li>
                <strong>You approve and send the replacement</strong>
                <span>The same Prepare and Send steps as any invoice. Nothing goes to {client} until then.</span>
              </li>
            </ol>
            <ColHead title="Who approves the void" note="Finance Lead" />
            <div className="st-line">
              <span className="inv-initials" aria-hidden="true">
                {initials(lead)}
              </span>
              <span className="st-line__body">
                <strong>{lead} · Finance Lead</strong>
                <span>{approver ? 'You approve this void. You may approve it even though you are the one asking for it.' : 'The Finance Lead approves this void. Until then nothing changes.'}</span>
              </span>
              <span className="st-line__when">{approver ? 'This page' : 'Waiting'}</span>
            </div>
            <ColHead title="Preview" note="Number is given when the replacement is approved" />
            <p className="inv-para">
              <span className="inv-mono">Replacement · replaces {inv.number}</span>
              <br />
              <small className="inv-aside">Same stage, {inv.stage?.name ?? 'the same stage'}, and the same amount unless Chidi’s draft changes it.</small>
            </p>
            <ColHead title="If the invoice is already paid" note="Not here" />
            <p className="inv-para">
              <span className="st-note">{PSL_TO_CONFIRM}</span> An invoice with payments recorded can’t be corrected here. {PSL_TO_CONFIRM} how it is corrected.
            </p>
            <p className="st-foot">Opened from More · Correct this invoice on a sent invoice.</p>
          </>
        ) : (
          <p className="inv-empty">There is no issued invoice to correct yet.</p>
        )
      }
      receipt={
        <Receipt
          title="Correction · updates as you write"
          card={phone}
          lines={lines}
          action={press}
          note={approver ? 'Records you, the time and your reason. The button stays off until a reason is written.' : 'Records you, the time and your reason; the Finance Lead approves the void.'}
          back={
            <Button kind="link" onClick={onBack}>
              Back to the invoice
            </Button>
          }
          reference={reference}
        />
      }
    />
  );
}

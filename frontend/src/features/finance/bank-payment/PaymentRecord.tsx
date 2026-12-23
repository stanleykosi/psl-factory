'use client';

import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';

import { ApiError } from '@/api/errors';
import { Breadcrumb, Button, Callout, Checkbox, DateField, FileUpload, formatDayTime, Loading, MoneyField, PageTitle, Panel, RadioGroup, StateTag, Table, Tag, TextArea, TextField, useToastWhen, type FileState } from '@/components';
import { validIds } from '@/features/finance/reminder/model';
import { PAYMENTS_PATH, unpadAmount } from '@/features/finance/payments/model';
import { usePhoneBack } from '@/shell/AppShell';
import { SignedOutState } from '@/shell/FrameStates';

import { availableStage, details, options, proofLink, save, type Detail, type InvoicePath, type Options, type Stage } from './service';
import './bank-payment.css';

const labels = { record: 'Record payment', supply: 'Confirm amount', verify: 'Verify payment', allocate: 'Apply to invoice' };
const saved = {
  record: 'Payment recorded. Check verification before applying it to the invoice.',
  supply: 'Amount recorded. Check the new proof before verification.',
  verify: 'Payment verified. Applying it to the invoice is a separate step.',
  allocate: 'Payment applied. Check the updated invoice balance.',
};
const basis = { gross_including_tax: 'including tax', net_excluding_tax: 'excluding tax', unknown: 'tax basis unknown' };
const roleWords = (role: string) => role.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase());
const money = (amount: string | null, currency: string) => amount == null ? 'Unknown' : `${currency} ${unpadAmount(amount)}`;
type Read = { invoice: Options; receipt: Detail | null } | { error: string; signedOut: boolean };

function hold(invoice: Options, receipt: Detail | null) {
  if (!receipt) return invoice.reporting_hold || 'Open a payment from this customer to review it.';
  if (receipt.reversed) return 'This payment was reversed. It cannot be applied to an invoice.';
  if (receipt.verified_lot_id === null) return receipt.verification_hold || 'Verification is unavailable for this payment. Check the proof and who may verify it.';
  if (receipt.allocation_hold) return receipt.allocation_hold;
  if (invoice.remaining_due == null) return 'The invoice balance is unknown. Check the invoice before applying payment.';
  return 'There is no payment to apply here or this step needs another authorised person.';
}

function ReceiptFacts({ path, receipt }: { path: InvoicePath; receipt: Detail }) {
  const facts = receipt.reported;
  const report = proofLink(path, receipt, 'report');
  const verification = proofLink(path, receipt, 'verification');
  return (
    <Panel head={`Payment · ${facts.transaction_ref}`} headingLevel={2} bodyClassName="bank-payment__stack">
      <strong>{money(facts.amount, facts.currency)} · {basis[facts.amount_basis]}</strong>
      <span>{facts.source} · {formatDayTime(facts.received_at)}</span>
      <span>
        {receipt.reversed ? <Tag tone="neutral">Reversed</Tag> : receipt.verified_lot_id === null ? <Tag tone="waiting">Awaiting verification</Tag> : <StateTag state="verified" />}
      </span>
      {receipt.verified_lot_id !== null && <span>Still available to apply · {money(receipt.remaining_cash, facts.currency)}</span>}
      {report && <a className="psl-link" href={report} target="_blank" rel="noopener noreferrer">Open bank statement</a>}
      {verification && <a className="psl-link" href={verification} target="_blank" rel="noopener noreferrer">Open verification proof</a>}
    </Panel>
  );
}

type FormProps = {
  invoice: Options;
  receipt: Detail | null;
  stage: Stage;
  busy: boolean;
  issue: string;
  onSave: (form: HTMLFormElement, role: string | undefined, file: File | undefined) => void;
};

function PaymentForm({ invoice, receipt, stage, busy, issue, onSave }: FormProps) {
  const [reason, setReason] = useState('');
  const [chosen, setChosen] = useState<string>();
  const [tax, setTax] = useState<string>();
  const [receivedAt, setReceivedAt] = useState('');
  const [amount, setAmount] = useState('');
  const [file, setFile] = useState<File>();
  const roles = stage === 'verify' ? receipt!.verification_roles : stage === 'allocate' ? receipt!.allocation_roles : [];
  const role = roles.length === 1 ? roles[0] : chosen;
  const proofRequired = stage === 'record' || stage === 'supply' || (stage === 'verify' && receipt?.independent_file_required);
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    onSave(event.currentTarget, role, file);
  };
  return (
    <Panel head={labels[stage]} headingLevel={2} kind={stage === 'record' ? 'default' : 'decide'}>
      <form onSubmit={submit}>
        <fieldset className="bank-payment__stack" disabled={busy}>
          {roles.length > 1 ? (
            <RadioGroup legend="Acting as" value={chosen} onChange={setChosen}
              options={roles.map(value => ({ value, label: roleWords(value) }))} />
          ) : role && <span>Acting as {roleWords(role)}</span>}
          {stage === 'record' && (
            <>
              {invoice.reporting_hold && <Callout kind="warning">{invoice.reporting_hold}</Callout>}
              {invoice.bank_source ? <span>Bank source · {invoice.bank_source}</span> : <TextField label="Bank source reference" name="source" required maxLength={100} />}
              <TextField label="Bank transaction reference" name="transaction_ref" required maxLength={100} autoComplete="off" />
              <DateField time label="Bank date and time (Lagos)" value={receivedAt} onChange={setReceivedAt} />
              {/* eslint-disable-next-line no-restricted-syntax -- carries the chosen time into the form data the save reads */}
              <input type="hidden" name="received_at" value={receivedAt} />
              {invoice.basis === 'unknown' && <RadioGroup name="amount_basis" legend="Amount on the statement" value={tax} onChange={setTax}
                options={[{ value: 'gross_including_tax', label: 'Including tax' }, { value: 'net_excluding_tax', label: 'Excluding tax' }]} />}
            </>
          )}
          {stage !== 'verify' && (
            <>
              <MoneyField maxDecimals={8} currency={invoice.currency} label={stage === 'allocate' ? 'Amount to apply' : 'Amount received'} value={amount} onChange={value => setAmount(value ?? '')}
                hint={`${invoice.currency} · ${basis[invoice.basis]}`} />
              {/* eslint-disable-next-line no-restricted-syntax -- carries the typed amount into the form data the save reads */}
              <input type="hidden" name="amount" value={amount} />
            </>
          )}
          {proofRequired && (
            <>
              <TextField label="Statement reference" name="locator" required maxLength={100} />
              <FileUpload label={stage === 'verify' ? 'Independent bank statement (PDF)' : 'Bank statement (PDF)'} accept={['.pdf']} maxBytes={null}
                state={file ? { status: 'uploaded', name: file.name, size: file.size } satisfies FileState : undefined}
                onFile={setFile} onRemove={() => setFile(undefined)} />
            </>
          )}
          {(stage === 'supply' || stage === 'allocate') && (
            <TextArea label={stage === 'supply' ? 'How was this amount confirmed?' : 'Why does this payment belong to this invoice?'}
              required name="reason" value={reason} onChange={event => setReason(event.target.value)} limit={2000} maxLength={2000} />
          )}
          {stage === 'record' && <Checkbox name="confirmed" required label={`The statement matches this customer, the amount, tax treatment and currency (${invoice.currency}).`} />}
          {stage === 'verify' && <Checkbox name="confirmed" required label="I checked these payment details against the bank statement." />}
          {stage === 'allocate' && <Checkbox name="confirmed" required label={`Apply this amount to ${invoice.reference} only.`} />}
          {issue && <Callout kind="problem">{issue}</Callout>}
          <Button type="submit" busy={busy} busyLabel="Saving…" disabled={busy || (roles.length > 0 && !role) || (stage !== 'verify' && !amount) || (proofRequired && !file) || (stage === 'record' && (!receivedAt || (invoice.basis === 'unknown' && !tax)))}>{labels[stage]}</Button>
        </fieldset>
      </form>
    </Panel>
  );
}

function PaymentPage({ path }: { path: InvoicePath }) {
  const [selection, select] = useState<{ id: number | null }>({ id: null });
  const [read, setRead] = useState<Read>();
  const [busy, setBusy] = useState(false);
  const [issue, setIssue] = useState('');
  const [notice, setNotice] = useState('');
  useToastWhen(notice || null);
  const [check, setCheck] = useState('');
  const writing = useRef(false);
  const open = (id: number | null, message = '') => {
    setRead(undefined);
    setIssue('');
    setCheck('');
    setNotice(message);
    select({ id });
  };
  useEffect(() => {
    let active = true;
    async function load() {
      const [invoice, receipt] = await Promise.all([options(path), selection.id === null ? null : details(path, selection.id)]);
      if (invoice.issue_id !== path.issue_id || (receipt && (receipt.id !== selection.id || receipt.reported.customer !== invoice.customer || receipt.revision !== invoice.revision))) {
        throw new Error('The payment changed while you were checking it.');
      }
      if (active) setRead({ invoice, receipt });
    }
    void load().catch(error => {
      if (active) setRead({ error: error instanceof Error ? error.message : 'This payment is unavailable.', signedOut: error instanceof ApiError && error.kind === 'unauthenticated' });
    });
    return () => { active = false; };
  }, [path, selection]);

  if (!read) return <Loading>Checking invoice and payment details…</Loading>;
  if ('error' in read) {
    if (read.signedOut) return <SignedOutState pathname={`${PAYMENTS_PATH}/${path.case_id}/invoices/${path.issue_id}/record`} />;
    return <Callout kind="problem">
      {notice && 'The change was saved, but we couldn’t refresh the details. '}{read.error}{' '}
      <Button kind="link" onClick={() => open(selection.id, notice)}>Check again</Button>
      {selection.id !== null && <Button kind="link" onClick={() => open(null)}>Back to this customer</Button>}
    </Callout>;
  }
  const { invoice, receipt } = read;
  const stage = availableStage(invoice, receipt);
  async function submit(form: HTMLFormElement, role: string | undefined, file: File | undefined) {
    if (writing.current || check || !stage) return;
    writing.current = true;
    setBusy(true);
    setIssue('');
    setNotice('');
    try {
      const result = await save(path, invoice, receipt, form, role, file);
      open(result.receipt_id, saved[stage]);
    } catch (error) {
      if (error instanceof ApiError && ['invalid', 'bad_request', 'csrf', 'rate_limited'].includes(error.kind)) {
        setIssue(error.fields.map(field => field.message).join(' ') || error.message);
      } else {
        // A lost answer must never cause a second payment or allocation.
        setCheck(error instanceof ApiError && error.status >= 400 && error.status < 500
          ? error.message : 'We couldn’t confirm the change. Check the bank reference and balance before doing anything else.');
      }
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  return (
    <>
      <Panel head={invoice.reference} headingLevel={2} bodyClassName="bank-payment__facts">
        <strong>{invoice.customer}</strong>
        <span>Billed · {money(invoice.issue_amount, invoice.currency)} · {basis[invoice.basis]}</span>
        <strong>Still owed · {money(invoice.remaining_due, invoice.currency)}</strong>
      </Panel>
      {check ? (
        <Callout kind="warning">{check}{' '}<Button kind="link" onClick={() => open(selection.id)}>Check current records</Button></Callout>
      ) : (
        <div className="bank-payment__grid">
          <div className="bank-payment__stack">
            {receipt && <ReceiptFacts path={path} receipt={receipt} />}
            {!receipt && invoice.remaining_due != null && unpadAmount(invoice.remaining_due) === '0.00'
              ? <Callout kind="info">This invoice has been paid in full. Open a payment to check its proof and allocation.</Callout>
              : stage ? <PaymentForm invoice={invoice} receipt={receipt} stage={stage} busy={busy} issue={issue} onSave={submit} />
              : <Callout kind="info">{hold(invoice, receipt)}</Callout>}
          </div>
          <Panel head="Recent customer payments" headingLevel={2} bodyClassName="bank-payment__stack">
            <span>Check the bank reference before recording a new payment. These payments may cover other invoices.</span>
            {receipt && <Button kind="secondary" disabled={busy} onClick={() => open(null)}>Back to this customer</Button>}
            <Table
              caption="Recent customer payments"
              empty="No recent payments to show."
              rows={invoice.recent}
              rowKey={({ id }) => String(id)}
              rowState={({ id }) => (receipt?.id === id ? 'current' : undefined)}
              columns={[
                { key: 'ref', header: 'Bank reference', cell: ({ id, facts }) => <Button kind="link" disabled={busy || receipt?.id === id} onClick={() => open(id)}>{facts.transaction_ref}</Button> },
                { key: 'amount', header: 'Amount', num: true, cell: ({ facts }) => money(facts.amount, facts.currency) },
                { key: 'date', header: 'Received', cell: ({ facts }) => formatDayTime(facts.received_at) },
              ]}
            />
          </Panel>
        </div>
      )}
    </>
  );
}

export function PaymentRecord({ caseId, issueId }: { caseId: string; issueId: string }) {
  usePhoneBack({ label: 'Payments', href: PAYMENTS_PATH });
  const path = useMemo(() => ({ case_id: caseId, issue_id: Number(issueId) }), [caseId, issueId]);
  return (
    <div className="bank-payment__stack">
      <Breadcrumb items={[{ label: 'Payments', href: PAYMENTS_PATH }]} className="bank-payment__back" />
      <PageTitle size={36} phoneSize={26}>Invoice payment</PageTitle>
      {validIds(caseId, issueId) ? <PaymentPage key={`${caseId}/${issueId}`} path={path} /> : <Callout kind="warning">This invoice is unavailable.</Callout>}
    </div>
  );
}

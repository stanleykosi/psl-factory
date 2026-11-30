'use client';

// The add form (SCR-13-desktop-delegation panel; the same form in the phone sheet), now a draft (F-74). The role comes first: the people
// and the proofs on offer are those the server returns for that role. Save attaches the proof (a PDF the person checked, or one already
// recorded), then sends the draft. The submission key is made once per opening and reused when the save is sent again, so a lost answer
// cannot make a second draft. Checks here are format only; every other rule is the server's, and a refusal keeps the entries.
import { useId, useRef, useState, type ReactNode } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, DateField, Select, TextField } from '@/components';

import { readDelegationOptions, saveDelegationDraft, type DelegationOptions } from './api';
import { draftBody } from './delegation';
import { lagosToday } from './format';
import { OutcomeNotice, type Notice } from './Notice';
import { ProofFields, useProof } from './ProofFields';
import { useRead } from './read';
import { CHANGED, failureNotice, isUncertain, LOST, useSetupWrite } from './writes';

export const NOTE = "Delegating can't give anyone authority they don't already have. Decisions made by the delegate are recorded under their own name.";
export const LIMITED = 'Names shown are limited to what you may see.';
const NO_ROLES = 'No roles are open to delegate yet.';

type Field = 'role' | 'principal' | 'delegate' | 'starts' | 'ends' | 'reason';
const FIELD_ORDER: Field[] = ['role', 'principal', 'delegate', 'starts', 'ends', 'reason'];
const FIELD_LABELS: Record<Field, string> = { role: 'Role', principal: 'From', delegate: 'To', starts: 'Starts', ends: 'Ends', reason: 'Reason' };
/** The server names `effective` and `evidence` too; the form shows them where the person entered them. */
const SERVER_FIELDS: Record<string, Field | 'proof'> = { role: 'role', principal: 'principal', delegate: 'delegate', starts: 'starts', ends: 'ends', effective: 'starts', reason: 'reason', evidence: 'proof' };

/** "Check these fields: To, Ends." from the fields the server named; the server's own message when it names none the form has. */
export function invalidMessage(message: string, names: string[]): string {
  const labels = FIELD_ORDER.filter((f) => names.some((n) => SERVER_FIELDS[n] === f)).map((f) => FIELD_LABELS[f]);
  if (names.some((n) => SERVER_FIELDS[n] === 'proof')) labels.push('Proof');
  return labels.length === 0 ? message : `Check ${labels.length === 1 ? 'this field' : 'these fields'}: ${labels.join(', ')}.`;
}

type Entries = { role?: string; principal?: string; delegate?: string; starts: string; ends: string; reason: string };
const EMPTY: Entries = { starts: '', ends: '', reason: '' };

/** Desktop: everything in the panel. Phone: the fields and note in the sheet's body, the buttons in its footer. */
export type FormFrame = (parts: { fields: ReactNode; actions: ReactNode; note: ReactNode }) => ReactNode;
const inPanel: FormFrame = ({ fields, actions, note }) => (
  <div className="setup-deleg__form">
    {fields}
    {actions}
    {note}
  </div>
);

type Props = {
  caseId: string;
  /** The draft was saved: its configuration id. The page shows it under "Waiting for review". */
  onSaved: (configurationId: number) => void;
  onCancel: () => void;
  frame?: FormFrame;
};

type RoleRead = { status: 'idle' } | { status: 'loading' } | { status: 'error' } | { status: 'ready'; data: DelegationOptions };

export function DelegationForm({ caseId, onSaved, onCancel, frame = inPanel }: Props) {
  const id = useId();
  const roles = useRead(() => readDelegationOptions(caseId));
  const [roleRead, setRoleRead] = useState<RoleRead>({ status: 'idle' });
  const asking = useRef(0);
  const [entries, setEntries] = useState<Entries>(EMPTY);
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({});
  const [top, setTop] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [revision, setRevision] = useState<number | null>(null);
  const [key] = useState(() => crypto.randomUUID());
  const [unsure, setUnsure] = useState(false);
  const [step, setStep] = useState<'proof' | 'draft'>('draft');
  const { busy, run } = useSetupWrite();

  const options = roleRead.status === 'ready' ? roleRead.data : undefined;
  const proof = useProof(caseId, (options?.proofs ?? []).map((p) => ({ id: p.id, label: `Recorded decision ${p.id} (version ${p.version})` })));
  const fieldId = (field: Field) => `${id}-${field}`;

  const change = (patch: Partial<Entries>, ...fields: Field[]) => {
    setEntries((e) => ({ ...e, ...patch }));
    setErrors((e) => {
      const next = { ...e };
      for (const f of fields) delete next[f];
      return next;
    });
  };

  /** The people, proofs and revision the server returns for a role. Latest request wins. */
  const loadRole = async (role: string) => {
    const mine = ++asking.current;
    setRoleRead({ status: 'loading' });
    try {
      const data = await readDelegationOptions(caseId, role);
      if (mine !== asking.current) return;
      setRoleRead({ status: 'ready', data });
      setRevision(data.revision);
    } catch {
      if (mine === asking.current) setRoleRead({ status: 'error' });
    }
  };

  const showProblems = (found: Partial<Record<Field, string>>) => {
    setErrors(found);
    const first = FIELD_ORDER.find((f) => found[f]);
    if (first) document.getElementById(fieldId(first))?.focus();
  };

  const submit = async () => {
    if (busy || unsure || !options || revision === null || !entries.role) return;
    const found: Partial<Record<Field, string>> = {};
    const principal = options.people.find((p) => String(p.id) === entries.principal);
    const delegate = options.people.find((p) => String(p.id) === entries.delegate);
    if (!principal) found.principal = 'Choose who is delegating.';
    if (!delegate) found.delegate = 'Choose who to delegate to.';
    if (entries.starts === '') found.starts = 'Enter the start date, for example 18 Nov 2026.';
    if (entries.ends === '') found.ends = 'Enter the end date, for example 25 Nov 2026.';
    else if (entries.starts !== '' && entries.ends < entries.starts) found.ends = "Ends can't be before Starts.";
    setTop(null);
    setNotice(null);
    const proofOk = proof.check();
    if (Object.keys(found).length > 0 || !proofOk || !principal || !delegate) {
      showProblems(found);
      return;
    }

    let held = revision;
    const result = await run(async () => {
      setStep('proof');
      const evidence = await proof.attach(held, (next) => {
        held = next;
        setRevision(next);
      });
      setStep('draft');
      return saveDelegationDraft(
        caseId,
        draftBody(
          { role: entries.role!, principal: principal.id, delegate: delegate.id, starts: entries.starts, ends: entries.ends, reason: entries.reason, evidence },
          { revision: held, source: options.source_configuration, key },
        ),
      );
    });
    setStep('draft');
    if (!result) return;
    if (result.ok) {
      onSaved(result.value.configuration_id);
      return;
    }
    const { error } = result;
    if (error.kind === 'invalid' || error.kind === 'bad_request') {
      const named = error.fields.map((f) => f.name);
      setTop(invalidMessage(error.message, named));
      const marked: Partial<Record<Field, string>> = {};
      for (const f of error.fields) {
        const field = SERVER_FIELDS[f.name];
        if (field === 'proof') proof.mark('choice', f.message);
        else if (field) marked[field] ??= f.message;
        else if (f.name === 'decision_reference') proof.mark('reference', f.message);
      }
      showProblems(marked);
      return;
    }
    if (error.kind === 'too_large' || error.kind === 'unsupported') proof.mark('file', failureNotice(error).text);
    if (error.kind === 'stale') {
      // The entries stay; the people, proofs and revision are read again for the same role.
      setNotice({ tone: 'problem', text: error.message || CHANGED });
      await loadRole(entries.role);
      return;
    }
    if (isUncertain(error)) setUnsure(true);
    if (error.kind === 'unauthenticated') {
      setNotice({ tone: 'problem', text: 'You’re signed out. Sign in again; nothing was saved.' });
      return;
    }
    setNotice(failureNotice(error));
  };

  const checkAgain = async () => {
    const fresh = await roles.refresh();
    if (!(fresh instanceof ApiError)) {
      setUnsure(false);
      setNotice(null);
    }
  };

  if (roles.state.status === 'loading') return <p className="setup-help">Loading…</p>;
  if (roles.state.status === 'error') {
    const failure = roles.state.error;
    return (
      <div className="setup-deleg__form">
        <Callout kind="problem">{failure.kind === 'forbidden' || failure.kind === 'not_found' ? 'You can’t add a delegation here.' : 'We couldn’t load the delegation options.'}</Callout>
        <Button kind="secondary" onClick={() => void roles.retry()}>
          Try again
        </Button>
      </div>
    );
  }
  const available = roles.state.data.roles;
  const ready = options !== undefined && revision !== null;
  const people = (options?.people ?? []).map((p) => ({ value: String(p.id), label: p.label }));

  const fields = (
    <>
      {notice && <OutcomeNotice notice={notice} />}
      {unsure && (
        <div>
          <p className="setup-help">{LOST}</p>
          <Button kind="secondary" size="sm" onClick={() => void checkAgain()}>
            Check again
          </Button>
        </div>
      )}
      {top && <Callout kind="problem">{top}</Callout>}
      {available.length === 0 && <p className="setup-help">{NO_ROLES}</p>}
      <Select
        id={fieldId('role')}
        label="Role"
        placeholder="Choose a role"
        options={available.map((r) => ({ value: r, label: r }))}
        value={entries.role}
        disabled={available.length === 0 || busy}
        error={errors.role}
        onChange={(role) => {
          change({ role, principal: undefined, delegate: undefined }, 'role', 'principal', 'delegate');
          void loadRole(role);
        }}
      />
      {roleRead.status === 'loading' && <p className="setup-help">Loading people…</p>}
      {roleRead.status === 'error' && (
        <div>
          <p className="setup-help setup-help--error">We couldn’t load the people for this role.</p>
          <Button kind="secondary" size="sm" onClick={() => entries.role && void loadRole(entries.role)}>
            Try again
          </Button>
        </div>
      )}
      {options?.limited && <p className="setup-help">{LIMITED}</p>}
      <Select
        id={fieldId('principal')}
        label="From"
        placeholder="Choose who is delegating"
        options={people}
        value={entries.principal}
        disabled={!ready || busy}
        error={errors.principal}
        onChange={(principal) => change({ principal }, 'principal', 'delegate')}
      />
      <Select
        id={fieldId('delegate')}
        label="To"
        placeholder="Choose a delegate"
        options={people}
        value={entries.delegate}
        disabled={!ready || busy}
        error={errors.delegate}
        onChange={(delegate) => change({ delegate }, 'delegate')}
      />
      <fieldset className="setup-deleg__dates">
        <legend className="psl-label">Dates</legend>
        <DateField id={fieldId('starts')} label="Starts" value={entries.starts} today={lagosToday()} error={errors.starts} onChange={(starts) => change({ starts }, 'starts', 'ends')} />
        <DateField id={fieldId('ends')} label="Ends" value={entries.ends} today={lagosToday()} error={errors.ends} onChange={(ends) => change({ ends }, 'ends')} />
      </fieldset>
      <TextField id={fieldId('reason')} label="Reason" optional value={entries.reason} error={errors.reason} onChange={(e) => change({ reason: e.target.value }, 'reason')} />
      {ready && <ProofFields fields={proof.fields} disabled={busy} />}
    </>
  );
  const actions = (
    <>
      <Button size="lg" block busy={busy} busyLabel={step === 'proof' ? 'Attaching proof…' : 'Saving…'} disabled={!ready || unsure || !entries.role} onClick={() => void submit()}>
        Save as draft
      </Button>
      <Button kind="secondary" block disabled={busy} onClick={onCancel}>
        Cancel
      </Button>
    </>
  );
  return frame({ fields, actions, note: <p className="setup-footnote">{NOTE}</p> });
}

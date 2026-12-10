'use client';

// F-97, then the L04 Engagement boards (10 Dec 2026): the engagement's own page, one station at a time. Project details (Tola has filled
// what the record holds; the PM changes it in place and confirms), Assign the PM (skipped when the project's one appointment already
// names the PM), Registered (the hand-off receipt: Planning has started). Which step is open is the response's `actions`; the choices
// are the response's own lists. Sending, locking and error words are useWorkCommand's, and the result is told from the re-read, never
// the 201. The station on screen is the work page's (useViewedStation); a past station reads the record and changes nothing.
import { useRouter } from 'next/navigation';
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, formatDayTime, Tag, TextArea, useIsPhone, useToastWhen } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowInput, RowText, type Changed } from '@/features/stations/rows';
import { useViewedStation } from '@/features/stations/viewing';
import { useReference } from '@/features/stations/useReference';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { engagementSections, NOT_RECORDED, type Engagement, type Readback } from './model';

import '@/features/stations/stations.css';

const REASON_LIMIT = 2000;
const VALUE_LIMIT = 120;
const LOCKED = 'Check the page before trying again.';
const DONE: Record<string, string> = {
  'engagement.assign': 'The project manager is recorded.',
  'engagement.details': 'The details are recorded.',
  'engagement.register': 'The project is registered.',
  'engagement.reassess': 'The check is recorded.',
};

type Station = 'details' | 'assign' | 'registered';

/** The station to show when the work page does not say (its tracking read is not in): the first step that is not done. */
export function stationOf(e: Engagement): Station {
  if (e.registration_id !== null) return 'registered';
  if (e.details === null) return 'details';
  if (e.assignment_id === null) return 'assign';
  return 'registered';
}

/** "11 Jan 2027" from a plain date. */
function dateWords(date: string | null | undefined): string {
  if (!date) return NOT_RECORDED;
  const d = new Date(`${date}T12:00:00`);
  return Number.isNaN(d.getTime()) ? date : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
const money = (e: Engagement) => (e.contract_total === null ? null : `${e.contract_currency === 'NGN' || e.contract_currency === null ? '₦' : `${e.contract_currency} `}${Number(e.contract_total).toLocaleString('en-NG', { maximumFractionDigits: 2 })}`);
const first = (name: string) => name.split(' ')[0];

/** Everything a station draws from: the read, the form and the press. */
type Model = {
  e: Engagement;
  phone: boolean;
  field: (name: string, fallback?: string) => string;
  set: (name: string) => (value: string) => void;
  reset: () => void;
  press: (command: CommandDescriptor, inputs: Record<string, unknown>) => Promise<void>;
  action: (command: CommandDescriptor | null, label: string, held: string | null, run: () => void) => PrimaryAction | undefined;
  caseId: string | null;
};

const was = (now: string, baseline: string | null | undefined): Changed => (baseline && baseline.trim() !== '' && now.trim() !== baseline.trim() ? { was: baseline } : null);

export function EngagementActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const e: Engagement = readback.engagement;
  const viewed = useViewedStation();
  const station: Station = viewed === 'details' || viewed === 'assign' || viewed === 'registered' ? viewed : stationOf(e);
  const phone = useIsPhone();
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [last, setLast] = useState<string | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const caseId = /^\/api\/v1\/projects\/([0-9a-f-]{36})$/.exec(e.project.url)?.[1] ?? null;
  const locked = commands.some((c) => send.lockedReason(c.id) !== null);
  const byId = (id: string) => commands.find((c) => c.id === id);
  const open = (id: string, action: Engagement['actions'][number]) => {
    const c = byId(id);
    return c && e.actions.includes(action) ? c : null;
  };

  const press = async (command: CommandDescriptor, inputs: Record<string, unknown>) => {
    setLast(command.id);
    await send.run(command, inputs);
  };
  const action = (command: CommandDescriptor | null, label: string, held: string | null, run: () => void): PrimaryAction | undefined => {
    if (!command) return undefined;
    const reason = held ?? command.disabledReason ?? send.lockedReason(command.id) ?? (locked ? LOCKED : null);
    return { label, onClick: run, reason, busy: send.pending === command.id && !send.lockedReason(command.id), busyLabel: 'Working…', disabled: send.busy };
  };
  const done = send.notice?.kind === 'success' ? send.notice.text.replace(/^Done\./, DONE[last ?? ''] ?? 'Recorded.') : null;
  useToastWhen(done);

  const reassess = open('engagement.reassess', 'reassess');
  const model: Model = {
    e,
    phone,
    field: (name, fallback = '') => form[name] ?? fallback,
    set: (name) => (value) => setForm((all) => ({ ...all, [name]: value })),
    reset: () => setForm({}),
    press,
    action,
    caseId,
  };
  const reference = useReference([{ key: 'records', label: 'The engagement’s records', body: <Records readback={readback} /> }]);
  const problem = send.notice?.kind === 'error' ? (
    <>
      {send.notice.text}
      {send.notice.detail && <> {send.notice.detail}</>}
    </>
  ) : null;

  return (
    <ReceiptProblem.Provider value={problem}>
      <div className="wr-actions">
        {e.finding && <Callout kind="warning">{e.finding}</Callout>}
        {reassess && <CheckAgain command={reassess} e={e} model={model} />}
        {station === 'details' && <DetailsStation model={model} commands={{ details: open('engagement.details', 'details'), register: open('engagement.register', 'register') }} reference={reference.links} />}
        {station === 'assign' && <AssignStation model={model} command={open('engagement.assign', 'assign')} reference={reference.links} />}
        {station === 'registered' && <RegisteredStation model={model} command={open('engagement.register', 'register')} reference={reference.links} />}
        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}

/** The engagement's own records (where it came from, what was agreed, what registering created), behind Reference. */
function Records({ readback }: { readback: Readback }) {
  return (
    <>
      {engagementSections(readback).map((section) => (
        <SectionView key={section.key} section={section} level={3} />
      ))}
    </>
  );
}

function CheckAgain({ command, e, model }: { command: CommandDescriptor; e: Engagement; model: Model }) {
  const reason = model.field('reason');
  const [tried, setTried] = useState(false);
  const act = model.action(command, command.label, null, () => {
    setTried(true);
    if (!reason.trim()) return;
    void model.press(command, { capture_id: e.capture?.id ?? null, reason });
  });
  return (
    <section className="wr-block" aria-label="Check again">
      <h3 className="wr-head">Check again after a change</h3>
      <TextArea label="Why" limit={REASON_LIMIT} value={reason} error={tried && !reason.trim() ? 'Say why you are checking again.' : undefined} onChange={(ev) => model.set('reason')(ev.target.value)} />
      {act && (
        <Button kind="primary" disabled={act.disabled || act.reason !== null} busy={act.busy} busyLabel="Working…" reason={act.reason} onClick={act.onClick}>
          {act.label}
        </Button>
      )}
    </section>
  );
}

// --- station 1: project details ----------------------------------------------------------------------------------------------

function DetailsStation({ model, commands, reference }: { model: Model; commands: { details: CommandDescriptor | null; register: CommandDescriptor | null }; reference: ReactNode }) {
  const { e, phone, field, set } = model;
  const { details: d, register: r } = commands;
  const needs = e.registration_needs;
  const one = d !== null && r !== null && e.details === null;
  const editable = d !== null;
  const proofs = e.source_proofs;
  const plans = proofs.filter((p) => p.kind === 'plan');
  const proof = proofs.find((p) => p.id === e.capture?.evidence_id) ?? proofs[0] ?? null;
  const planId = e.request_source_id ?? e.details?.plan_id ?? plans[0]?.id ?? null;
  const baseRef = e.capture?.reference ?? '';
  const ref = field('reference', e.details?.reference ?? baseRef);
  const start = field('start', e.details?.planned_start ?? '');
  const brief = field('brief', e.details?.brief ?? '');
  const contact = e.contact;
  // The primary contact is added right here (finding 40): name, title and email, the email required. A contact already recorded with an
  // email is shown; "Change" opens the same form. Its evidence is the engagement's own record, taken by the server.
  const changing = field('c_change') === '1';
  const askContact = editable && (contact === null || !contact.email.trim() || changing);
  const cClient = field('c_client', contact?.client_name ?? '').trim();
  const cName = field('c_name', contact?.name ?? '').trim();
  const cRole = field('c_role', contact?.role ?? '').trim();
  const cEmail = field('c_email', contact?.email ?? '').trim();
  const typedContact = askContact && [cClient, cName, cRole, cEmail].some(Boolean);
  const contactHeld =
    (askContact && needs.client_contact && !typedContact && 'Add the primary client contact: name, title and email.') ||
    (typedContact && !cClient && 'Add the client’s name.') ||
    (typedContact && !cName && 'Add the contact’s name.') ||
    (typedContact && !cEmail && 'Add the contact’s email. Registering the project needs it.') ||
    (typedContact && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cEmail) && 'Enter a valid email address for the contact.') ||
    null;
  const roles = e.registration_roles;
  const role = roles.length === 1 ? roles[0] : field('reg_role');
  const changes = [
    { key: 'reference', name: 'Project ID', now: ref, was: baseRef },
    { key: 'start', name: 'Planned start', now: start, was: e.details?.planned_start ?? null },
    { key: 'brief', name: 'Description', now: brief, was: e.details?.brief ?? null },
  ].filter((c) => was(c.now, c.was) !== null);
  const total = money(e);

  const held =
    (!e.capture && 'There is no captured request to attach the details to.') ||
    (!ref.trim() && 'Add the project ID.') ||
    (needs.planned_start && !start && 'Choose the planned start date.') ||
    (needs.brief && !brief.trim() && 'Describe the client request in a sentence or two.') ||
    contactHeld ||
    (!askContact && needs.client_contact && e.project_contact_id === null && 'The primary client contact is missing. Add it below.') ||
    (!proof && 'There is no source on file to attach the details to.') ||
    (planId === null && 'There is no plan source on file to attach the details to.') ||
    (one && roles.length > 1 && !role && 'Choose the role you are acting in.') ||
    null;
  const details = { capture_id: e.capture?.id, reference: ref.trim(), plan_id: planId, evidence_id: proof?.id, checked: true, planned_start: start || null, contact_id: typedContact ? null : e.project_contact_id, brief: brief.trim(),
    ...(typedContact ? { contact: { client_name: cClient, name: cName, role: cRole, email: cEmail } } : {}) };
  const confirm = model.action(one ? r : d, 'Confirm project details', held, () => {
    if (!e.capture || !proof || planId === null) return;
    if (one && r) void model.press(r, { role, value: ref.trim(), plan_id: planId, details_id: null, evidence_id: proof.id, details });
    else if (d) void model.press(d, details);
  });

  const filled = [e.project_name, contact?.client_name, total, ref, start].filter(Boolean).length;
  const lines: ReceiptLine[] = [
    { key: 'value', label: 'Contract value', value: total ?? NOT_RECORDED },
    ...(e.billing_stage_count !== null ? [{ key: 'stages', label: 'Billing stages', sub: 'From the SOW split', value: e.billing_stage_count }] : []),
    { key: 'start', label: 'Planned start', value: dateWords(start || null), sub: was(start, e.details?.planned_start ?? null) ? <>was <s>{dateWords(e.details?.planned_start)}</s></> : undefined },
    { key: 'contact', label: 'Primary contact', value: typedContact ? first(cName || NOT_RECORDED) : contact ? first(contact.name) : NOT_RECORDED },
  ];
  const who = e.steps.details;
  return (
    <StationLayout
      id="station-details"
      label="Project details"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{phone ? <span><strong>Tola’s project details.</strong> Tap a field to change it.</span> : 'Tola’s project details · change anything'}</span>}
      badge={changes.length > 0 ? <Tag tone="person">{changes.length === 1 ? '1 FIELD CHANGED' : `${changes.length} FIELDS CHANGED`}</Tag> : undefined}
      work={
        <>
          <ColHead title={e.contract_total !== null ? 'From the signed SOW' : 'From the project record'} note={`Tola filled ${filled} fields`} />
          <FieldRow label="Project name" why="This is the name the project already has in the factory.">
            <RowText label="Project name">{e.project_name}</RowText>
          </FieldRow>
          <FieldRow label="Client" why="The client named on the project’s contact record.">
            <RowText label="Client">{(typedContact ? cClient : contact?.client_name) || NOT_RECORDED}</RowText>
          </FieldRow>
          <FieldRow label="Contract value" why="This is the total fee in the signed SOW, not the Costing price before negotiation. It is read from the SOW and cannot be changed here.">
            <RowText label="Contract value">{total ?? NOT_RECORDED}</RowText>
          </FieldRow>
          <FieldRow label="Planned start" changed={was(start, e.details?.planned_start ?? null)} why="Tola has no start date in the signed SOW. Enter the date the team plans to start; it stays tentative until the team confirms the plan.">
            <RowInput label="Planned start" type="date" value={start} readOnly={!editable} onChange={set('start')} />
          </FieldRow>
          <FieldRow label="Project ID" changed={was(ref, baseRef)} why="This is the identifier Tola captured from the engagement source. The project-identifier rule checks it when the project is registered.">
            <RowInput label="Project ID" maxLength={VALUE_LIMIT} value={ref} readOnly={!editable} onChange={set('reference')} />
          </FieldRow>
          <FieldRow label="Project description" changed={was(brief, e.details?.brief ?? null)} why="A sentence or two about what the client asked for. Registering a live project needs it.">
            <RowInput label="Project description" maxLength={2000} value={brief} readOnly={!editable} onChange={set('brief')} />
          </FieldRow>
          <ColHead title="Primary contact" note={typedContact ? 'Added here' : contact ? 'From the client record' : 'Not added yet'} />
          {askContact ? (
            <>
              <FieldRow label="Client" why="The client’s name as it should appear on the project.">
                <RowInput label="Client name" maxLength={160} value={field('c_client', contact?.client_name ?? '')} onChange={set('c_client')} />
              </FieldRow>
              <FieldRow label="Contact name" why="The person at the client who is the project’s primary contact.">
                <RowInput label="Contact name" maxLength={160} value={field('c_name', contact?.name ?? '')} onChange={set('c_name')} />
              </FieldRow>
              <FieldRow label="Title" why="Their role at the client, for example Head of supply.">
                <RowInput label="Title" maxLength={100} value={field('c_role', contact?.role ?? '')} onChange={set('c_role')} />
              </FieldRow>
              <FieldRow label="Email" why="Registering the project needs the primary contact’s email.">
                <RowInput label="Email" type="email" maxLength={254} value={field('c_email', contact?.email ?? '')} onChange={set('c_email')} />
              </FieldRow>
              {changing && (
                <div className="st-add">
                  <Button kind="text" size="sm" onClick={() => model.set('c_change')('')}>
                    Keep the recorded contact
                  </Button>
                </div>
              )}
            </>
          ) : (
            <>
              <FieldRow label="Primary contact" bare why="The primary contact is the one on the client record for this project.">
                {contact ? <ChoiceGroup label="Primary contact" choices={[{ value: String(contact.id), label: `${contact.name}${contact.role ? ` · ${contact.role}` : ''}` }]} value={String(contact.id)} onChange={() => undefined} readOnly /> : <RowText label="Primary contact">No primary contact yet</RowText>}
              </FieldRow>
              {editable && contact && (
                <div className="st-add">
                  <Button kind="text" size="sm" onClick={() => model.set('c_change')('1')}>
                    Change the contact
                  </Button>
                </div>
              )}
            </>
          )}
          {one && roles.length > 1 && (
            <FieldRow label="Acting as">
              <ChoiceGroup label="Acting as" choices={roles.map((x) => ({ value: x, label: x }))} value={role || null} onChange={set('reg_role')} />
            </FieldRow>
          )}
          <p className="st-foot">{editable ? 'The primary contact you add here is also recorded on the client page.' : 'These are the details recorded for this project.'}</p>
        </>
      }
      receipt={
        <Receipt
          title="Project · updates as you change"
          lines={lines}
          summary={{ label: 'Contract value', value: total ?? NOT_RECORDED }}
          card
          action={editable ? confirm : undefined}
          note={
            editable ? (
              <>
                Records you and the time when you confirm. Nothing to upload: the signed SOW is the proof.{one ? ' Registering the project starts Planning.' : ''}
              </>
            ) : who ? (
              <>Confirmed by {who.by}, {formatDayTime(who.at)}.</>
            ) : (
              'Waiting for the project’s PM to confirm these details.'
            )
          }
          back={
            editable && changes.length > 0 ? (
              <Button kind="link" onClick={model.reset}>
                Back to all of Tola’s details
              </Button>
            ) : undefined
          }
          reference={reference}
        >
          <div>
            <p className="sl-label">Changed from Tola</p>
            <p className="sl-receipt__note">
              {changes.length === 0 ? (
                'Nothing changed yet. Everything is as Tola filled it.'
              ) : (
                <>
                  <strong>{changes.length === 1 ? '1 field.' : `${changes.length} fields.`}</strong> {changes.map((c) => `${c.name} is ${c.key === 'start' ? dateWords(c.now) : c.now}; Tola had ${c.key === 'start' ? dateWords(c.was) : c.was}.`).join(' ')}
                </>
              )}
            </p>
          </div>
          <p className="sl-receipt__note">{e.assignment_automatic ? 'The project’s PM is already named, so registering starts Planning.' : 'The PMO Lead checks who runs the project next, then Planning starts.'}</p>
        </Receipt>
      }
    />
  );
}

// --- station 2: assign the PM ------------------------------------------------------------------------------------------------

function AssignStation({ model, command, reference }: { model: Model; command: CommandDescriptor | null; reference: ReactNode }) {
  const { e, phone, field, set } = model;
  const named = e.assignment_id !== null;
  const automatic = e.assignment_automatic && named;
  const roles = e.assignment_roles;
  const pick = field('pm');
  const role = roles.length === 1 ? roles[0] : field('assign_role');
  const proof = e.source_proofs.find((p) => p.id === e.capture?.evidence_id) ?? e.source_proofs[0] ?? null;
  const chosen = e.managers.find((m) => String(m.id) === pick);
  const held = (!pick && 'Choose the project manager.') || (!role && 'Choose the role you are acting in.') || (!proof && 'There is no source on file to attach this choice to.') || null;
  const act = model.action(command, chosen ? `Assign ${first(chosen.name)} as PM` : 'Assign the PM', held, () => {
    if (!command || !proof) return;
    void model.press(command, { pm_id: Number(pick), role, evidence_id: proof.id });
  });
  const step = e.steps.assignment;
  const lines: ReceiptLine[] = [
    { key: 'project', label: 'Project', value: e.project_name },
    { key: 'pm', label: 'PM', value: e.pm ? first(e.pm.name) : chosen ? first(chosen.name) : NOT_RECORDED },
    { key: 'details', label: 'Project details', sub: e.steps.details ? `By ${e.steps.details.by}, ${formatDayTime(e.steps.details.at)}` : undefined, value: e.details ? 'Confirmed' : 'Not yet' },
  ];
  return (
    <StationLayout
      id="station-assign"
      label="Who runs this project"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{automatic ? 'Who runs this project · already named' : 'Who runs this project'}</span>}
      badge={automatic ? <Tag tone="done">ALREADY NAMED · SKIPPED</Tag> : undefined}
      work={
        <>
          <ColHead title={automatic ? 'Named by Costing' : 'The project’s PM'} note={automatic ? 'No action needed' : named ? 'Recorded' : command ? 'Choose one' : 'Waiting'} />
          {e.pm && (
            <FieldRow label={e.pm.name} bare why={automatic ? 'Costing already names this person as the project’s PM, so the PMO Lead is not asked to choose one.' : 'This is the person recorded as the project’s accountable PM.'}>
              <RowText label="Project manager">
                <strong>{e.pm.name}</strong> · {e.pm.role}
                {step && !automatic && <> · recorded by {step.by}, {formatDayTime(step.at)}</>}
              </RowText>
            </FieldRow>
          )}
          {command && !named && (
            <>
              <ColHead title="Choose the project manager" note={e.managers.length === 1 ? '1 person' : `${e.managers.length} people`} />
              <div className="st-choicerow">
                <ChoiceGroup label="Project manager" choices={e.managers.map((m) => ({ value: String(m.id), label: m.name }))} value={pick || null} onChange={set('pm')} />
              </div>
              {roles.length > 1 && (
                <FieldRow label="Acting as">
                  <ChoiceGroup label="Acting as" choices={roles.map((x) => ({ value: x, label: x }))} value={role || null} onChange={set('assign_role')} />
                </FieldRow>
              )}
            </>
          )}
          {!command && !named && <p className="st-foot">Waiting for the PMO Lead to choose the project manager.</p>}
          {named && <p className="st-foot">{automatic ? 'Nothing for you to fix. The PM is the project’s one appointment.' : 'The PM is recorded. Registering the project starts Planning for them.'}</p>}
        </>
      }
      receipt={
        <Receipt
          title="Registration · what happens next"
          lines={lines}
          card={phone}
          action={command && !named ? act : undefined}
          note={command && !named ? 'Records you and the time. Nothing to upload.' : automatic ? 'Nothing to record on this station.' : undefined}
          reference={reference}
        >
          <p className="sl-receipt__note">Registering creates the project record and starts Planning for the PM.</p>
        </Receipt>
      }
    />
  );
}

// --- station 3: registered ---------------------------------------------------------------------------------------------------

function RegisteredStation({ model, command, reference }: { model: Model; command: CommandDescriptor | null; reference: ReactNode }) {
  const { e, phone } = model;
  const router = useRouter();
  const registered = e.registration_id !== null;
  const roles = e.registration_roles;
  const role = roles.length === 1 ? roles[0] : model.field('reg_role');
  const total = money(e);
  const held = (!e.details && 'Confirm the project details first.') || (roles.length > 1 && !role && 'Choose the role you are acting in.') || null;
  const register = model.action(command, 'Register the project', held, () => {
    if (!e.details) return;
    void model.press(command!, { role, value: e.details.reference, plan_id: e.details.plan_id, details_id: e.details.id, evidence_id: e.details.evidence_id });
  });
  const planning = e.planning_work_id !== null ? `/work/${e.planning_work_id}` : null;
  const step = (when: { at: string; by: string } | null) => (when ? formatDayTime(when.at) : '');
  const mark = (ok: boolean) => <span className={ok ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">{ok ? '✓' : '·'}</span>;
  const line = (key: string, ok: boolean, title: string, text: ReactNode, when?: string) => (
    <div key={key} className="st-line">
      {mark(ok)}
      <span className="st-line__body">
        <strong>{title}</strong>
        <span>{text}</span>
      </span>
      {when && <span className="st-line__when">{when}</span>}
    </div>
  );
  const ref = e.details?.reference ?? e.capture?.reference ?? NOT_RECORDED;
  return (
    <StationLayout
      id="station-registered"
      label="Registered"
      title={<span className="sl-work__who"><AgentAvatar agent="tola" size={32} />{registered ? 'Registered · Planning has started' : 'Registered · Planning starts when you register'}</span>}
      badge={registered ? <Tag tone="done">DONE</Tag> : undefined}
      work={
        <>
          <ColHead title={registered ? 'Hand-off receipt' : 'What registering does'} note={registered && e.steps.registration ? dateWords(e.steps.registration.at.slice(0, 10)) : undefined} />
          {line('record', registered, 'Project record created', `${e.project_name} · ${ref}${total ? ` · ${total}` : ''}`, step(e.steps.registration))}
          {line('pm', e.assignment_id !== null, 'PM confirmed', e.pm ? `${e.pm.name}${e.assignment_automatic ? ' · the project’s appointment' : e.steps.assignment ? ` · recorded by ${e.steps.assignment.by}` : ''}` : 'Not recorded yet', step(e.steps.assignment))}
          {line('contact', e.contact !== null, 'Client contact saved', e.contact ? `${e.contact.name}${e.contact.role ? `, ${e.contact.role}` : ''}` : 'No primary contact recorded', step(e.steps.details))}
          {line('planning', e.planning_work_id !== null, 'Planning work created', e.planning_work_id !== null ? `Assigned to ${e.pm ? e.pm.name : 'the PM'} · Planning has started` : 'Created when the project is registered')}
          {command && !registered && roles.length > 1 && (
            <FieldRow label="Acting as">
              <ChoiceGroup label="Acting as" choices={roles.map((x) => ({ value: x, label: x }))} value={role || null} onChange={model.set('reg_role')} />
            </FieldRow>
          )}
          <p className="st-foot">{registered ? 'Nothing is left to do on this line. The receipt stays with the project.' : 'Registering needs the confirmed project details.'}</p>
        </>
      }
      receipt={
        <Receipt
          title={registered ? 'Hand-off · Planning starts' : 'Registration · what happens next'}
          lines={[
            { key: 'registered', label: 'Registered', value: registered ? 'Yes' : 'Not yet' },
            { key: 'planning', label: 'Planning work', value: e.planning_work_id !== null ? 'Created' : 'Not yet' },
            { key: 'start', label: 'Planned start', value: dateWords(e.details?.planned_start) },
          ]}
          card={phone}
          action={registered ? (planning ? { label: 'Open Planning', onClick: () => router.push(planning), reason: null } : undefined) : command ? register : undefined}
          note={registered ? 'Nothing more to record on this line. Opening Planning continues in a new piece of work.' : command ? 'Records you and the time. Nothing to upload.' : 'Waiting for the project’s PM to register the project.'}
          reference={reference}
        />
      }
    />
  );
}

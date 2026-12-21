'use client';

// /setup/who-does-what: who holds each business role on this workspace's decisions. The list is read as it stands; changes are made to a
// working copy and sent as one draft with the signed decision it stands on. A draft changes nothing: it is reviewed and put in force in
// Rules. The people on offer and "can draft" come from the server (real access to the workspace; policy.configure).
// 4 Dec 2026: a person's staff role decides what they approve. The rows a staff role gives are kept in force by the platform and shown
// read-only; the editable list holds the exceptions only, and the server adds the automatic rows back to every draft.
import { Suspense, useId, useMemo, useState } from 'react';

import { Button, Callout, DateField, EmptyState, Select, Table, Tag, useToast } from '@/components';

import { loadVersions, VersionList, type Loaded } from './VersionList';

import { readAppointments, saveAppointmentDraft, type AppointmentSaved, type AppointmentsRead } from './api';
import { addProblem, byRole, combined, COMBINED_NOTE, currentRows, currentWindows, dayText, defaultWindow, draftBody, nameOf, NOT_CURRENT, OFFERED, peopleIn, roleLabel, rolesFor, staffRows, windowProblem, type Role, type Row, type Windows } from './appointments';
import { lagosToday } from './format';
import { OutcomeNotice, type Notice } from './Notice';
import { ProofFields, useProof } from './ProofFields';
import { useRead } from './read';
import { SetupReadState } from './ReadStates';
import { ScopedPage } from './SetupScope';
import { useSetupPhoneBack, useSetupRead } from './SetupFrame';
import { CHANGED, failureNotice, isUncertain, LOST, useSetupWrite } from './writes';

export function AppointmentsPageView() {
  return (
    <Suspense>
      <ScopedPage>{({ caseId }) => <AppointmentsBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function AppointmentsBody({ caseId }: { caseId: string }) {
  const { state, retry, refresh } = useRead(async () => {
    const [appointments, versions] = await Promise.all([
      readAppointments(caseId),
      loadVersions(caseId, 'D05.role_principal_assignments').catch(() => undefined),
    ]);
    return { appointments, versions };
  });
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="who does what" />;
  return <Appointments caseId={caseId} read={state.data.appointments} initialVersions={state.data.versions} reload={refresh} />;
}

function Appointments({ caseId, read, initialVersions, reload }: { caseId: string; read: AppointmentsRead; initialVersions?: Loaded; reload: () => Promise<unknown> }) {
  const id = useId();
  const toast = useToast();
  const [rows, setRows] = useState<Row[]>(() => currentRows(read));
  const [removed, setRemoved] = useState<Row[]>([]);
  const [windows, setWindows] = useState<Windows>(() => currentWindows(read));
  const [windowErrors, setWindowErrors] = useState<Record<number, string>>({});
  // Names of the people already named come with the appointments, so read-only viewers see them too.
  const [people, setPeople] = useState(() => [...read.people, ...read.appointments.filter((a) => !read.people.some((p) => p.id === a.user_id)).map((a) => ({ id: a.user_id, label: a.name }))]);
  const [more, setMore] = useState(read.next_page);
  const [role, setRole] = useState<Role | undefined>();
  const [person, setPerson] = useState<string | undefined>();
  const [addError, setAddError] = useState<string | undefined>();
  const [effective, setEffective] = useState(lagosToday());
  const [revision, setRevision] = useState(read.case_revision);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [unsure, setUnsure] = useState(false);
  const [saved, setSaved] = useState<AppointmentSaved | null>(null);
  const [step, setStep] = useState<'proof' | 'draft'>('draft');
  const { busy, run } = useSetupWrite();
  const proof = useProof(caseId, read.proofs.map((p) => ({ id: p, label: `Recorded decision ${p}` })));
  const startWindows = useMemo(() => currentWindows(read), [read]);
  const changed = removed.length > 0 || rows.some((r) => r.origin === 'added') || Object.keys(startWindows).some((u) => windows[Number(u)] && !windows[Number(u)].sent);
  const bundles = combined(rows);
  const notCurrent = new Set(read.appointments.filter((a) => a.eligibility === 'eligibility_window_not_current').map((a) => a.user_id));
  const groups = byRole(rows);
  const automatic = useMemo(() => staffRows(read), [read]);

  const loadMore = async () => {
    if (more === null) return;
    try {
      const next = await readAppointments(caseId, more);
      setPeople((p) => [...p, ...next.people.filter((n) => !p.some((x) => x.id === n.id))]);
      setMore(next.next_page);
    } catch {
      setNotice({ tone: 'problem', text: 'We couldn’t load more people. Try again.' });
    }
  };

  const add = () => {
    if (!role || !person) {
      setAddError(!role ? 'Choose a role.' : 'Choose a person.');
      return;
    }
    const problem = addProblem(rows, Number(person), role);
    if (problem) {
      setAddError(problem);
      return;
    }
    const userId = Number(person);
    const added = rolesFor(role).filter((each) => !rows.some((r) => r.role === each && r.userId === userId)).map((each) => ({ userId, role: each, origin: 'added' as const }));
    setRows((r) => [...r, ...added]);
    if (rows.filter((r) => r.userId === userId).length + added.length > 1) setWindows((w) => (w[userId] ? w : { ...w, [userId]: defaultWindow() }));
    setPerson(undefined);
    setAddError(undefined);
    setSaved(null);
  };

  // Removing a person from Head of PMO (PMO Lead) removes both rows.
  const remove = (group: { role: Role; rows: Row[] }, userId: number) => {
    const gone = group.rows.filter((x) => x.userId === userId);
    setRows((r) => r.filter((x) => !gone.includes(x)));
    setRemoved((r) => [...r, ...gone.filter((x) => x.origin === 'current')]);
    setSaved(null);
  };

  const undo = (row: Row) => {
    const back = removed.filter((x) => x.userId === row.userId && rolesFor(x.role).includes(row.role));
    setRemoved((r) => r.filter((x) => !back.includes(x)));
    setRows((r) => [...r, ...back]);
  };

  const submit = async () => {
    if (busy || unsure) return;
    setNotice(null);
    if (rows.length === 0 && automatic.length === 0) {
      setNotice({ tone: 'problem', text: 'Add at least one person before saving a draft.' });
      return;
    }
    if (!changed) {
      setNotice({ tone: 'problem', text: 'Nothing has changed yet.' });
      return;
    }
    const problems = Object.fromEntries(bundles.flatMap((b) => { const p = windowProblem(windows[b.userId]); return p ? [[b.userId, p]] : []; }));
    setWindowErrors(problems);
    if (Object.keys(problems).length > 0) return;
    if (!proof.check()) return;
    let held = revision;
    const result = await run(async () => {
      setStep('proof');
      const evidence = await proof.attach(held, (next) => {
        held = next;
        setRevision(next);
      });
      setStep('draft');
      return saveAppointmentDraft(caseId, draftBody(rows, { revision: held, latest: read.latest_id, evidence, effective }, windows));
    });
    setStep('draft');
    if (!result) return;
    if (result.ok) {
      setSaved(result.value);
      toast.show('Saved as a draft. Review it below to put it in force.');
      void reload();
      return;
    }
    const { error } = result;
    if (error.kind === 'forbidden') return setNotice(failureNotice(error));
    if (error.kind === 'stale') return setNotice({ tone: 'problem', text: `${error.message || CHANGED} Reload the page to see the latest list; your choices here are kept until you do.` });
    if (error.kind === 'too_large' || error.kind === 'unsupported') proof.mark('file', failureNotice(error).text);
    if (isUncertain(error)) setUnsure(true);
    setNotice(failureNotice(error));
  };

  const checkAgain = async () => {
    const fresh = await reload();
    if (!(fresh instanceof Error)) {
      setUnsure(false);
      setNotice(null);
    }
  };

  const personOptions = people.map((p) => ({ value: String(p.id), label: p.label }));
  const reason = read.can_draft ? undefined : 'You don’t have permission to change this setting.';

  return (
    <div className="setup-page setup-appoint">
      <h2 className="cmp-sr">Who does what</h2>
      <p className="setup-plain">
        Business decisions check this list. A person’s staff role already names them for the roles it decides: the PMO Lead as Head of PMO, the Finance Lead for Finance, the HR lead for HR, and the CEO and CTO as themselves. Naming a person does not give them any other access.
      </p>
      {read.active_id === null && automatic.length === 0 && <Callout kind="info">No one is named for any role yet. Department leads and executives appear here when they accept their invitation.</Callout>}

      <h3 className="setup-subhead">From staff roles (automatic)</h3>
      {automatic.length === 0 ? (
        <p className="setup-help">No department leads or executives have joined yet. They appear here when they accept their invitation.</p>
      ) : (
        <Table
          caption="From staff roles"
          className="setup-table"
          columns={[
            { key: 'role', header: 'DECIDES AS', cell: (r) => r.role },
            { key: 'name', header: 'PERSON', cell: (r) => r.name },
            { key: 'staff', header: 'BECAUSE THEY ARE', cell: (r) => r.staffRole },
          ]}
          rows={automatic}
          rowKey={(r) => `${r.userId}-${r.role}`}
          empty="No department leads or executives have joined yet."
        />
      )}

      <h3 className="setup-subhead">Exceptions</h3>
      <p className="setup-help">
        A project’s PM, and anyone acting in a role their staff role does not give, for example someone standing in as Head of PMO while the PMO Lead is away. Each change is reviewed and put in force in Rules.
      </p>
      {groups.length === 0 ? (
        <EmptyState title="No exceptions.">{null}</EmptyState>
      ) : (
        <Table
          caption="Exceptions"
          className="setup-table"
          columns={[
            { key: 'role', header: 'ROLE', cell: (g) => roleLabel(g.role) },
            { key: 'people', header: 'PEOPLE', cell: (g) => peopleIn(g).map((r) => nameOf(people, r.userId) + (r.origin === 'added' ? ' (to add)' : '')).join(', ') },
            {
              key: 'change',
              header: 'CHANGE',
              cell: (g) => (
                <span className="setup-appoint__actions">
                  {peopleIn(g).map((r) => (
                    <Button key={`${r.userId}-${r.role}`} kind="secondary" size="sm" disabled={!read.can_draft || busy} reason={reason} onClick={() => remove(g, r.userId)}>
                      Remove {nameOf(people, r.userId)}
                    </Button>
                  ))}
                </span>
              ),
            },
          ]}
          rows={groups}
          rowKey={(g) => g.role}
          empty="No exceptions."
        />
      )}
      {removed.length > 0 && (
        <ul className="setup-appoint__removed" aria-label="To remove">
          {removed.filter((r, i) => removed.findIndex((x) => x.userId === r.userId && roleLabel(x.role) === roleLabel(r.role)) === i).map((r) => (
            <li key={`${r.userId}-${r.role}`}>
              <Tag tone="neutral">To remove</Tag> {nameOf(people, r.userId)} · {roleLabel(r.role)}
              <Button kind="secondary" size="sm" disabled={busy} onClick={() => undo(r)}>Keep {nameOf(people, r.userId)}</Button>
            </li>
          ))}
        </ul>
      )}

      {bundles.length > 0 && (
        <section className="setup-appoint__combined" aria-label="Holds more than one role">
          <h3 className="setup-subhead">Holds more than one role</h3>
          <p className="setup-help">{COMBINED_NOTE}</p>
          {bundles.map((b) => {
            const w = windows[b.userId];
            const name = nameOf(people, b.userId);
            const edit = (patch: { from?: string; until?: string }) => {
              setWindows((all) => ({ ...all, [b.userId]: { from: all[b.userId]?.from ?? '', until: all[b.userId]?.until ?? '', ...patch } }));
              setWindowErrors((e) => ({ ...e, [b.userId]: '' }));
              setSaved(null);
            };
            return (
              <div key={b.userId} className="setup-appoint__window">
                <p className="setup-plain">{name} · {b.roles.join(' and ')}{w?.until ? ` · until ${dayText(w.until)}` : ''}</p>
                {notCurrent.has(b.userId) && w?.sent && <p className="setup-help">{NOT_CURRENT}</p>}
                {read.can_draft && (
                  <>
                    <DateField id={`${id}-wf-${b.userId}`} label={`From (${name})`} value={w?.from ?? ''} today={lagosToday()} disabled={busy} error={windowErrors[b.userId] || undefined} onChange={(v) => edit({ from: v })} />
                    <DateField id={`${id}-wu-${b.userId}`} label={`Until (${name})`} value={w?.until ?? ''} today={lagosToday()} disabled={busy} onChange={(v) => edit({ until: v })} />
                  </>
                )}
              </div>
            );
          })}
        </section>
      )}

      <section className="setup-appoint__add" aria-label="Add an exception">
        <h3 className="setup-subhead">Add an exception</h3>
        {!read.can_draft ? (
          <p className="setup-help">{reason}</p>
        ) : (
          <>
            <Select id={`${id}-role`} label="Role" placeholder="Choose a role" options={OFFERED.map((r) => ({ value: r, label: roleLabel(r) }))} value={role} disabled={busy} onChange={(v) => { setRole(v as Role); setAddError(undefined); }} />
            <Select id={`${id}-person`} label="Person" placeholder="Choose a person" options={personOptions} value={person} disabled={busy} error={addError} onChange={(v) => { setPerson(v); setAddError(undefined); }} />
            {more !== null && <Button kind="secondary" size="sm" onClick={() => void loadMore()}>Show more people</Button>}
            <Button kind="secondary" disabled={busy} onClick={add}>Add to the list</Button>
          </>
        )}
      </section>

      {read.can_draft && (
        <section className="setup-appoint__save" aria-label="Save as a draft">
          <h3 className="setup-subhead">Save as a draft</h3>
          <DateField id={`${id}-from`} label="Takes effect from" value={effective} today={lagosToday()} onChange={setEffective} />
          <ProofFields fields={proof.fields} disabled={busy} />
          {notice && <OutcomeNotice notice={notice} />}
          {unsure && (
            <div>
              <p className="setup-help">{LOST}</p>
              <Button kind="secondary" size="sm" onClick={() => void checkAgain()}>Check again</Button>
            </div>
          )}
          <Button size="lg" busy={busy} busyLabel={step === 'proof' ? 'Attaching proof…' : 'Saving…'} disabled={unsure || !changed} onClick={() => void submit()}>
            Save as draft
          </Button>
        </section>
      )}

      {saved && (
        <section className="setup-waiting" aria-label="Waiting for review">
          <h3 className="setup-subhead">Waiting for review</h3>
          <p className="setup-plain">Draft version {saved.version} is saved. It changes nothing until it has been reviewed and put in force below.</p>
        </section>
      )}
      {/* 4 Dec 2026: review and put Who does what in force here, not under an unrelated row of the Rules page. */}
      <section className="setup-versions" aria-label="Versions of Who does what">
        <h3 className="setup-subhead">Review and put in force</h3>
        <p className="setup-help">Each saved version shows here. Press Mark reviewed, then Put in force. Only the version in force counts.</p>
        <VersionList key={saved?.id ?? 0} caseId={caseId} label="Who does what" component="D05.role_principal_assignments" initial={saved ? undefined : initialVersions} />
      </section>
    </div>
  );
}

'use client';

// A draft in the thread (GET/POST …/draft, POST …/start). Values come only from what the person types or picks, or from the
// saved server draft; no assistant text, source label or link fills, enables or starts anything. "Start work" is enabled only
// for a saved draft that has not changed since the save, and sends that exact `draft_version`. A 409 locks the form until
// the person reloads; nothing is resent. "Started" is said only after the draft is read again and names the work.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, DateField, DraftCard, Link, Loading, Select, TextField, useToastWhen, VisuallyHidden, type DraftRow } from '@/components';

import { fetchDraft, fetchDraftOptions, fetchIntakeSources, saveDraft, startDraft } from './api';
import { NOT_PROVIDED, WRITE_UNSURE } from './labels';
import { workHref } from './model';
import type { DraftRead, DraftSubmission } from './types';

type Planning = Extract<DraftRead, { line: 'planning/v1' }>;
type Finance = Extract<DraftRead, { line: 'pmo-finance/v1' }>;
type Values = Record<string, string | number | null>;
type Choice = { id: number; label: string };
type Field = { key: string; label: string; items: Choice[]; next: number | null };

const OUT_OF_DATE = 'This draft is out of date. Reload to see the latest.';
const FINANCE_FIELDS = ['handoff', 'coverage', 'preparation', 'invoice'];
const FALLBACK_LABELS: Record<string, string> = { packet: 'Planning packet', handoff: 'Milestone handoff', coverage: 'Billing coverage', preparation: 'Billing preparation', invoice: 'Invoice' };
const MODES = [
  { value: 'completion', label: 'Completion' },
  { value: 'existing-preparation/v1', label: 'Existing preparation' },
];

const isEditable = (draft: DraftRead): draft is Planning | Finance => draft.line === 'planning/v1' || draft.line === 'pmo-finance/v1';

/** The form's values from a draft read: the saved draft, else the empty form for the line. */
function valuesOf(draft: Planning | Finance): Values {
  if (draft.line === 'planning/v1') return { reference: draft.draft?.reference ?? '', packet: draft.draft?.packet ?? null };
  const d = draft.draft;
  return { reference: d?.reference ?? '', handoff: d?.handoff ?? null, coverage: d?.coverage ?? null, preparation: d?.preparation ?? null, invoice: d?.invoice ?? null, mode: d?.mode ?? 'completion', due_date: d?.due_date ?? null };
}

const submission = (draft: Planning | Finance, version: number | null, values: Values): DraftSubmission =>
  ({ line: draft.line, case_revision: draft.case_revision, draft_version: version, draft: values }) as DraftSubmission;

export function DraftPanel({ turnId, caseId, reread }: { turnId: string; caseId: string; reread: () => Promise<unknown> }) {
  const [draft, setDraft] = useState<DraftRead>();
  const [loadError, setLoadError] = useState<ApiError>();
  const [values, setValues] = useState<Values>({});
  const [saved, setSaved] = useState<string>();
  const [fields, setFields] = useState<Field[]>([]);
  const [locked, setLocked] = useState(false);
  const [busy, setBusy] = useState<'save' | 'start'>();
  const [error, setError] = useState<string>();
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [note, setNote] = useState<string>();
  const [unsure, setUnsure] = useState(false);
  const [startedId, setStartedId] = useState<number>();
  const writing = useRef(false);
  useToastWhen(note);

  const adopt = useCallback((read: DraftRead) => {
    setDraft(read);
    if (isEditable(read)) {
      const next = valuesOf(read);
      setValues(next);
      setSaved(read.draft_version === null ? undefined : JSON.stringify(next));
    }
    if (read.started_work_id !== null) setStartedId(read.started_work_id);
  }, []);

  const load = useCallback(async () => {
    setLoadError(undefined);
    setLocked(false);
    setError(undefined);
    setUnsure(false);
    try {
      adopt(await fetchDraft(turnId));
    } catch (thrown) {
      setLoadError(thrown instanceof ApiError ? thrown : new ApiError(0, 'network', 'network_error', 'We could not reach PSL Factory. Check your connection and try again.'));
    }
  }, [adopt, turnId]);

  useEffect(() => {
    // One read when the card opens; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  // The source choices: draft-options names the fields (and says when the project's intake list serves them instead).
  const line = draft?.line;
  const editable = line === 'planning/v1' || line === 'pmo-finance/v1';
  useEffect(() => {
    if (!editable || !line) return undefined;
    let live = true;
    (async () => {
      try {
        const options = await fetchDraftOptions(turnId);
        const viaIntake = options.source_options_url !== null;
        const keys = viaIntake ? FINANCE_FIELDS : options.fields.map((f) => f.key);
        const labelOf = (key: string) => options.fields.find((f) => f.key === key)?.label ?? FALLBACK_LABELS[key] ?? key;
        const first = await Promise.all(
          keys.map(async (key) => {
            const page = viaIntake ? await fetchIntakeSources(caseId, 'pmo-finance/v1', key) : await fetchDraftOptions(turnId, key);
            return { key, label: labelOf(key), items: page.items, next: page.next_before } satisfies Field;
          }),
        );
        if (live) setFields(first);
      } catch {
        if (live) setFields([]);
      }
    })();
    return () => {
      live = false;
    };
  }, [editable, line, turnId, caseId]);

  async function more(key: string) {
    const field = fields.find((f) => f.key === key);
    if (!field || field.next === null) return;
    try {
      const page = draft?.line === 'pmo-finance/v1' && fields.length > 0 && FINANCE_FIELDS.includes(key) ? await fetchIntakeSources(caseId, 'pmo-finance/v1', key, field.next) : await fetchDraftOptions(turnId, key, field.next);
      setFields((all) => all.map((f) => (f.key === key ? { ...f, items: [...f.items, ...page.items], next: page.next_before } : f)));
    } catch {
      setError('Couldn’t load more choices. Try again.');
    }
  }

  if (loadError) {
    return (
      <p className="psl-error" role="alert">
        {loadError.kind === 'forbidden' ? 'You can’t open this draft.' : 'We couldn’t load the draft.'}{' '}
        {loadError.kind !== 'forbidden' && (
          <Button kind="secondary" size="sm" onClick={() => void load()}>
            Try again
          </Button>
        )}
      </p>
    );
  }
  if (!draft) return <Loading>Loading the draft…</Loading>;
  if (!isEditable(draft)) return <p className="psl-hint">This draft can’t be edited here.</p>;

  const dirty = saved !== JSON.stringify(values);
  const canStart = saved !== undefined && !dirty && draft.draft_version !== null && !locked && !busy;
  const complete = String(values.reference ?? '').trim() !== '' && (draft.line !== 'planning/v1' || values.packet !== null);
  const set = (key: string, value: string | number | null) => {
    setValues((all) => ({ ...all, [key]: value }));
    setProblems((all) => ({ ...all, [key]: '' }));
    setNote(undefined);
  };

  async function write(kind: 'save' | 'start') {
    if (writing.current || locked || !draft || !isEditable(draft)) return;
    writing.current = true;
    setBusy(kind);
    setError(undefined);
    setProblems({});
    setNote(undefined);
    setUnsure(false);
    try {
      if (kind === 'save') {
        const result = await saveDraft(turnId, submission(draft, draft.draft_version, values));
        if (result.kind === 'ok') {
          adopt(result.data);
          return setNote('Draft saved.');
        }
        if (result.kind === 'unsure') return setUnsure(true);
        return refused(result.error, 'You can’t save this draft.');
      }
      // Start sends the saved version with the saved values: the form is unchanged since the save.
      const result = await startDraft(turnId, submission(draft, draft.draft_version, JSON.parse(saved!) as Values));
      if (result.kind === 'unsure') return setUnsure(true);
      if (result.kind === 'refused') return refused(result.error, 'You can’t start this work.');
      try {
        const confirmed = await fetchDraft(turnId);
        adopt(confirmed);
        if (confirmed.started_work_id === null) setUnsure(true);
        void reread();
      } catch {
        setUnsure(true);
      }
    } finally {
      writing.current = false;
      setBusy(undefined);
    }
  }

  function refused(failure: ApiError, forbidden: string) {
    if (failure.kind === 'stale') return (setLocked(true), setError(OUT_OF_DATE));
    if (failure.kind === 'forbidden') return setError(forbidden);
    if (failure.kind === 'unauthenticated') return setError('Sign in again to continue.');
    setProblems(Object.fromEntries(failure.fields.map((f) => [f.name, f.message])));
    setError(failure.message);
  }

  const choiceOptions = (key: string, nullable: boolean) => {
    const field = fields.find((f) => f.key === key);
    const current = values[key];
    const list = (field?.items ?? []).map((item) => ({ value: String(item.id), label: item.label }));
    if (typeof current === 'number' && !list.some((o) => o.value === String(current))) list.unshift({ value: String(current), label: 'Saved choice' });
    return nullable ? [{ value: '', label: NOT_PROVIDED }, ...list] : list;
  };
  const choice = (key: string, nullable: boolean): DraftRow => {
    const field = fields.find((f) => f.key === key);
    const label = field?.label ?? FALLBACK_LABELS[key] ?? key;
    return {
      label,
      value: (
        <span className="as-field">
          <Select
            label={label}
            hideLabel
            placeholder={nullable ? NOT_PROVIDED : 'Choose one'}
            options={choiceOptions(key, nullable)}
            value={values[key] === null || values[key] === undefined ? (nullable ? '' : undefined) : String(values[key])}
            onChange={(next) => set(key, next === '' ? null : Number(next))}
            disabled={locked || startedId !== undefined}
            error={problems[key] || undefined}
          />
          {field?.next !== null && field?.next !== undefined && (
            <Button kind="text" size="sm" onClick={() => void more(key)}>
              Show more
            </Button>
          )}
        </span>
      ),
    };
  };

  const off = locked || startedId !== undefined;
  const rows: DraftRow[] = [
    {
      label: 'Work reference',
      value: (
        <span className="as-field">
          <TextField label={<VisuallyHidden>Work reference</VisuallyHidden>} maxLength={100} value={String(values.reference ?? '')} disabled={off} placeholder={NOT_PROVIDED} error={problems.reference || undefined} onChange={(event) => set('reference', event.target.value)} />
        </span>
      ),
    },
    ...(draft.line === 'planning/v1'
      ? [choice('packet', false)]
      : [
          ...FINANCE_FIELDS.map((key) => choice(key, true)),
          {
            label: 'Mode',
            value: <Select label="Mode" hideLabel placeholder="Choose one" options={MODES} value={String(values.mode)} onChange={(next) => set('mode', next)} disabled={off} />,
          },
          {
            label: 'Due date',
            value: (
              <span className="as-field">
                <DateField label="Due date" hideLabel value={String(values.due_date ?? '')} disabled={off} error={problems.due_date || undefined} onChange={(iso) => set('due_date', iso || null)} />
                {values.due_date === null && <span className="psl-hint">{NOT_PROVIDED}</span>}
              </span>
            ),
          },
        ]),
  ];

  const reason = !complete ? 'Fill in the reference and choose the source first.' : undefined;
  return (
    <>
      <DraftCard
        title={draft.line === 'planning/v1' ? 'Planning draft' : 'Invoice draft'}
        status="Draft"
        rows={rows}
        action={
          startedId === undefined ? (
            locked ? (
              <Button kind="secondary" onClick={() => void load()}>
                Reload
              </Button>
            ) : (
              <>
                <Button kind="secondary" busy={busy === 'save'} busyLabel="Saving…" disabled={busy !== undefined || !dirty || !complete} reason={dirty ? reason : undefined} onClick={() => void write('save')}>
                  Save draft
                </Button>
                <Button
                  kind="start"
                  busy={busy === 'start'}
                  busyLabel="Starting…"
                  disabled={!canStart}
                  reason={canStart ? undefined : 'Save the draft first. Start work uses the saved version.'}
                  onClick={() => void write('start')}
                >
                  Start work
                </Button>
              </>
            )
          ) : undefined
        }
        started={startedId !== undefined ? <>Work started. <Link href={workHref(startedId)}>Open the work item</Link></> : undefined}
      />
      {error && (
        <p className="psl-error" role="alert">
          {error}
        </p>
      )}
      {unsure && (
        <p className="psl-error" role="alert">
          {WRITE_UNSURE}{' '}
          <Button kind="secondary" size="sm" onClick={() => void load()}>
            Reload
          </Button>
        </p>
      )}
    </>
  );
}

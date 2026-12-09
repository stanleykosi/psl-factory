'use client';

// Line 9: Escalation decisions and verified communication — one-step Start work form (D-248).
// The person picks an open issue of the project and where it goes; Tola writes the reason from the issue's own record and the
// person confirms or changes it. POST /api/v1/projects/{case_id}/escalation-start records the request and starts the line.
import { useEffect, useRef, useState } from 'react';

import { Button, RadioGroup, Select, TextArea } from '@/components';
import { csrfHeader, liveApi } from '@/api/client';

import type { FieldValue } from '../intake';
import { START_TIMEOUT_MS } from '../useStartWork';
import type { LineForm, LineFormProps } from './index';

export const ESCALATION_KEY = 'pmo-escalation/v1';

export type EscalationBody = { case_revision: number; request_id: string; issue_id: number; to: 'internal' | 'client'; reason: string; background: true };
export type EscalationPrepared = { caseId: string; escalation: EscalationBody };
export const isEscalation = (prepared: unknown): prepared is EscalationPrepared =>
  typeof prepared === 'object' && prepared !== null && 'escalation' in prepared;

type IssueOption = { id: number; reference: string; title: string; severity: string; status: string; owner: string; days_open: number | null; can_escalate: boolean; reason: string | null };
type Options = { revision: number; issues: IssueOption[]; can_raise: boolean; deciders: string[] };
type Suggestion = { reason: string; why: string[]; written_by: string };

const textOf = (value: FieldValue | undefined) => (typeof value === 'string' ? value : '');

async function read<T>(url: string): Promise<T | null> {
  try {
    const res = await liveApi.GET(url as never, {} as never);
    return ((res as { data?: unknown }).data ?? null) as T | null;
  } catch {
    return null;
  }
}

const DESTINATIONS = [
  { value: 'internal', label: 'Internal', detail: 'Goes to the PMO. No client message.' },
  { value: 'client', label: 'To the client', detail: 'A PM or PMO Lead decides first, then a note is written for the client.' },
];

function EscalationFields({ values, setValue, errors, readOnly, caseId, onRevision }: LineFormProps) {
  const [options, setOptions] = useState<Options | null>(null);
  const [failed, setFailed] = useState(false);
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [whyOpen, setWhyOpen] = useState(false);
  const lastSuggested = useRef('');
  const issueId = textOf(values.issue_id);
  const to = textOf(values.to);

  useEffect(() => {
    if (!caseId) return undefined;
    let current = true;
    // One read per project: the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setFailed(false);
    read<Options>(`/api/v1/projects/${caseId}/escalation-start`).then((data) => {
      if (!current) return;
      if (data) {
        setOptions(data);
        onRevision(data.revision);
      } else setFailed(true);
    });
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  useEffect(() => {
    if (!caseId || !issueId || !to) return undefined;
    let current = true;
    read<Suggestion>(`/api/v1/projects/${caseId}/escalation-start/suggestion?issue_id=${issueId}&to=${to}`).then((data) => {
      if (!current || !data) return;
      setSuggestion(data);
      // Tola's wording fills the box only while the person has not written their own.
      if (!textOf(values.reason) || textOf(values.reason) === lastSuggested.current) {
        lastSuggested.current = data.reason;
        setValue('reason', data.reason);
      }
    });
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, issueId, to]);

  if (!caseId) return <p className="psl-hint">Choose a project to see its issues.</p>;
  if (failed) return <p role="alert">The project’s issues could not be read. Try again.</p>;
  if (!options) return <p className="psl-hint">Reading the project’s issues…</p>;
  if (options.issues.length === 0) return <p className="psl-hint">This project has no issues yet. Log an issue first, then escalate it.</p>;

  return (
    <>
      <Select
        label="From issue"
        placeholder="Choose an issue"
        disabled={readOnly}
        error={errors.issue_id}
        value={issueId || undefined}
        onChange={(v) => setValue('issue_id', v)}
        options={options.issues.map((i) => ({
          value: String(i.id),
          label: `${i.reference} · ${i.title}`,
          hint: `${i.severity}, ${i.status}, owner ${i.owner}`,
          disabledReason: i.can_escalate ? undefined : (i.reason ?? undefined),
        }))}
      />
      <RadioGroup
        legend="Escalate to"
        options={DESTINATIONS}
        value={to || undefined}
        error={errors.to}
        disabled={readOnly}
        onChange={(v) => setValue('to', v)}
      />
      <TextArea
        label="Why this is being escalated"
        hint={suggestion ? 'Tola wrote this from the issue’s records. Change it if it is not right.' : undefined}
        limit={2000}
        disabled={readOnly}
        value={textOf(values.reason)}
        error={errors.reason}
        onChange={(ev) => setValue('reason', ev.target.value)}
      />
      {suggestion ? (
        <div>
          <Button kind="text" aria-expanded={whyOpen} onClick={() => setWhyOpen(!whyOpen)}>
            Why?
          </Button>
          {whyOpen ? (
            <ul>
              {suggestion.why.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </>
  );
}

const TARGETS: Record<string, string> = { case_revision: 'project', request_id: 'general', issue_id: 'issue_id', to: 'to', reason: 'reason' };

export const pmoEscalation: LineForm = {
  key: ESCALATION_KEY,
  startLabel: 'Raise escalation',
  drawerTitle: 'Escalate and communicate',
  Form: EscalationFields,
  projectBound: ['issue_id', 'reason'],
  missing(values) {
    return [
      ...(textOf(values.issue_id) ? [] : [{ name: 'issue_id', label: 'From issue' }]),
      ...(textOf(values.to) ? [] : [{ name: 'to', label: 'Escalate to' }]),
      ...(textOf(values.reason).trim() ? [] : [{ name: 'reason', label: 'Why this is being escalated' }]),
    ];
  },
  buildBody(values, ctx): EscalationPrepared {
    return {
      caseId: ctx.caseId,
      escalation: {
        case_revision: ctx.caseRevision,
        request_id: ctx.idempotencyKey,
        issue_id: Number.parseInt(textOf(values.issue_id), 10),
        to: textOf(values.to) === 'client' ? 'client' : 'internal',
        reason: textOf(values.reason).trim(),
        background: true,
      },
    };
  },
  send(prepared) {
    if (!isEscalation(prepared)) return Promise.reject(new Error('Not an escalation start'));
    return liveApi.POST('/api/v1/projects/{case_id}/escalation-start' as never, {
      params: { path: { case_id: prepared.caseId }, ...csrfHeader },
      body: prepared.escalation as never,
      signal: AbortSignal.timeout(START_TIMEOUT_MS),
    } as never);
  },
  target: (name) => TARGETS[name],
};

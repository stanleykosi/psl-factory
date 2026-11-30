'use client';

// F-122 (SCR-52 setup): Leadership report. Project (the shell's), then Report, Audience, Period, Include, Template and Reference.
// It starts with the leadership intake route, not `POST /work`: the body is exactly the route's `start` action and the factory
// chooses the projects (D-33). The intake read gives the templates and whether every project is available; the case revision sent
// is the picker row's. Nothing here chooses an approver, an audience list or a source record.
import { useCallback, useEffect, useId, useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { LeadershipIntakeOptions } from '@/api/types';
import { Button, Callout, Checkbox, Skeleton } from '@/components';

import { IntakeField } from '../IntakeField';
import type { RangeValue } from '../intake';
import { RECORD_UNAVAILABLE } from '../labels';
import { RATE_LIMITED } from '../useStart';
import type { Field } from '../types';
import { START_TIMEOUT_MS } from '../useStartWork';
import type { LineForm, LineFormProps } from './index';
import { localMidnight } from './weeklyReport';

export const LEADERSHIP_KEY = 'pmo-leadership-report/v1';
export const ALL_PROJECTS = 'The report covers every project your role may report on. The factory chooses the project list.';
export const OWN_PROJECTS = 'You can only include the projects you have access to. This report will cover your own projects.';

type Kind = 'internal_tuesday' | 'monthly_executive';
type Audience = 'internal' | 'management';
type Domain = 'meetings' | 'actions' | 'milestones' | 'issues' | 'changes' | 'escalations';
export const DOMAINS: [Domain, string][] = [
  ['meetings', 'Meetings'],
  ['actions', 'Actions'],
  ['milestones', 'Milestones'],
  ['issues', 'Issues'],
  ['changes', 'Changes'],
  ['escalations', 'Escalations'],
];

/** The route's `start` body, exactly. */
export type LeadershipBody = {
  action: 'start';
  case_revision: number;
  key: string;
  reference: string;
  background: false;
  selection: { template_id: number | null; start_at: string; end_at: string; kind: Kind; audience: Audience; scope: { domains: Domain[] } };
  sections: null;
};
/** What the start sends: the project and the body, built once so "Check again" resends the same body and key. */
export type LeadershipPrepared = { caseId: string; leadership: LeadershipBody };
export const isLeadership = (prepared: unknown): prepared is LeadershipPrepared => typeof prepared === 'object' && prepared !== null && 'leadership' in prepared;

const KIND = { name: 'kind', label: 'Report', type: 'choice', required: true, options: [{ value: 'internal_tuesday', label: 'Internal Tuesday' }, { value: 'monthly_executive', label: 'Monthly executive' }] } as Field;
const AUDIENCE = { name: 'audience', label: 'Audience', type: 'choice', required: true, options: [{ value: 'internal', label: 'Internal' }, { value: 'management', label: 'Management' }] } as Field;
const FIXED_AUDIENCE = { name: 'audience', label: 'Audience', type: 'display', required: true, value: 'Internal' } as Field;
const PERIOD = { name: 'period', label: 'Period', type: 'date_range', required: true } as Field;
const REFERENCE = { name: 'reference', label: 'Reference', type: 'text', required: true } as Field;
const TEMPLATE = { name: 'template', label: 'Template', type: 'choice', required: true } as Field;
const NO_TEMPLATE = { name: 'template', label: 'Template', type: 'display', required: true, value: 'No template' } as Field;

const rangeOf = (value: unknown): RangeValue => (value && typeof value === 'object' && 'from' in value ? (value as RangeValue) : { from: '', to: '' });
const textOf = (value: unknown) => (typeof value === 'string' ? value : '');
export const kindOf = (values: Record<string, unknown>): Kind | null => (values.kind === 'internal_tuesday' || values.kind === 'monthly_executive' ? values.kind : null);
/** Tuesday is always Internal; monthly has no default. */
export const audienceOf = (values: Record<string, unknown>): Audience | null => (kindOf(values) === 'internal_tuesday' ? 'internal' : values.audience === 'internal' || values.audience === 'management' ? values.audience : null);
/** Included sources: all six until the person unticks one; kept in the fixed order. */
export const domainsOf = (values: Record<string, unknown>): Domain[] => {
  const chosen = typeof values.domains === 'string' ? values.domains.split(',') : DOMAINS.map(([d]) => d);
  return DOMAINS.map(([d]) => d).filter((d) => chosen.includes(d));
};
export const periodBackwards = (range: RangeValue) => range.from !== '' && range.to !== '' && range.to < range.from;

type Intake = { status: 'idle' } | { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: LeadershipIntakeOptions };

const readError = (error: ApiError) =>
  error.kind === 'not_found' || error.kind === 'forbidden' ? RECORD_UNAVAILABLE : error.kind === 'rate_limited' || error.status === 503 ? RATE_LIMITED : error.message;

/** `GET .../leadership-report-intake?kind=` for the chosen project; read again when the kind changes. */
function useIntake(caseId: string | null, kind: Kind | null) {
  const [intake, setIntake] = useState<Intake>({ status: 'idle' });
  const [attempt, setAttempt] = useState(0);
  const load = useCallback(async () => {
    if (!caseId || !kind) return setIntake({ status: 'idle' });
    setIntake({ status: 'loading' });
    try {
      setIntake({ status: 'ready', data: await call(liveApi.GET('/api/v1/projects/{case_id}/leadership-report-intake', { params: { path: { case_id: caseId }, query: { kind } } })) });
    } catch (error) {
      setIntake({ status: 'error', message: readError(error instanceof ApiError ? error : networkError()) });
    }
  }, [caseId, kind]);
  useEffect(() => {
    // One read per project and kind; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load, attempt]);
  return { intake, retry: () => setAttempt((n) => n + 1) };
}

function LeadershipFields({ values, setValue, errors, readOnly, caseId }: LineFormProps) {
  const kind = kindOf(values);
  const { intake, retry } = useIntake(caseId, kind);
  const domains = domainsOf(values);
  const domainsId = useId();
  const range = rangeOf(values.period);
  const templates = intake.status === 'ready' ? intake.data.templates : null;
  const templateValue = typeof values.template === 'string' ? values.template : undefined;

  // one template is chosen for the person, none reads "No template"; several are the person's choice
  useEffect(() => {
    if (!templates) return;
    if (templates.length === 0) setValue('template', 'none');
    else if (templates.length === 1) setValue('template', String(templates[0].id));
    else if (templateValue !== undefined && !templates.some((t) => String(t.id) === templateValue)) setValue('template', undefined);
    // the choice is set when a read lands, not on every change of the choice
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templates]);

  const toggle = (domain: Domain, on: boolean) => setValue('domains', DOMAINS.map(([d]) => d).filter((d) => (d === domain ? on : domains.includes(d))).join(','));
  const field = (f: Field, value: string | RangeValue | undefined, name: string) => (
    <IntakeField lineKey={LEADERSHIP_KEY} field={f} value={value} onChange={(v) => setValue(name, v)} parent={undefined} parentLabel={undefined} readOnly={readOnly} error={errors[name]} note={undefined} />
  );
  const templateField = { ...TEMPLATE, options: (templates ?? []).map((t) => ({ value: String(t.id), label: `${t.name} v${t.version}` })) } as Field;
  const backwards = periodBackwards(range);

  return (
    <>
      {field(KIND, kind ?? undefined, 'kind')}
      {kind === 'internal_tuesday' ? field(FIXED_AUDIENCE, undefined, 'audience') : field(AUDIENCE, typeof values.audience === 'string' ? values.audience : undefined, 'audience')}
      {field(PERIOD, range, 'period')}
      {backwards && <p className="psl-error">To can’t be before From.</p>}
      <fieldset className="psl-field sw-field" data-field="domains" aria-describedby={errors.domains ? `${domainsId}-error` : undefined}>
        <legend className="psl-label">Include</legend>
        {DOMAINS.map(([domain, label]) => (
          <Checkbox key={domain} label={label} checked={domains.includes(domain)} disabled={readOnly} onChange={(e) => toggle(domain, e.target.checked)} />
        ))}
        {errors.domains && (
          <span className="psl-error" id={`${domainsId}-error`}>
            {errors.domains}
          </span>
        )}
      </fieldset>
      {intake.status === 'loading' && <Skeleton aria-label="Loading the template and scope" />}
      {intake.status === 'error' && (
        <Callout kind="problem">
          {intake.message}{' '}
          <Button kind="secondary" size="sm" onClick={retry}>
            Try again
          </Button>
        </Callout>
      )}
      {intake.status === 'ready' && (
        <>
          <p className="psl-hint">{intake.data.all_projects_available ? ALL_PROJECTS : OWN_PROJECTS}</p>
          {templates && templates.length > 0 ? field(templateField, templateValue, 'template') : field(NO_TEMPLATE, undefined, 'template')}
        </>
      )}
      {field(REFERENCE, textOf(values.reference), 'reference')}
    </>
  );
}

/** The server's field names for this body, by control; a name not here is drawn as its own box. */
const TARGETS: Record<string, string> = {
  case_revision: 'project',
  action: 'general',
  key: 'general',
  background: 'general',
  sections: 'general',
  reference: 'reference',
  'selection.start_at': 'period',
  'selection.end_at': 'period',
  'selection.kind': 'kind',
  'selection.audience': 'audience',
  'selection.scope': 'domains',
  'selection.scope.domains': 'domains',
  'selection.template_id': 'template',
};

export const leadershipReport: LineForm = {
  key: LEADERSHIP_KEY,
  startLabel: 'Start report',
  drawerTitle: 'Leadership report',
  projectBound: ['template'],
  Form: LeadershipFields,
  missing(values) {
    const range = rangeOf(values.period);
    return [
      ...(kindOf(values) ? [] : [{ name: 'kind', label: 'Report' }]),
      ...(audienceOf(values) ? [] : [{ name: 'audience', label: 'Audience' }]),
      ...(range.from && range.to && !periodBackwards(range) ? [] : [{ name: 'period', label: 'A period ending on or after its start' }]),
      ...(domainsOf(values).length > 0 ? [] : [{ name: 'domains', label: 'At least one source' }]),
      ...(typeof values.template === 'string' ? [] : [{ name: 'template', label: 'Template' }]),
      ...(textOf(values.reference).trim() ? [] : [{ name: 'reference', label: 'Reference' }]),
    ];
  },
  buildBody(values, ctx): LeadershipPrepared {
    const range = rangeOf(values.period);
    const template = typeof values.template === 'string' && /^\d+$/.test(values.template) ? Number(values.template) : null;
    return {
      caseId: ctx.caseId,
      leadership: {
        action: 'start',
        case_revision: ctx.caseRevision,
        key: ctx.idempotencyKey,
        reference: textOf(values.reference).trim(),
        background: false,
        selection: {
          template_id: template,
          start_at: localMidnight(range.from),
          end_at: localMidnight(range.to, 1),
          kind: kindOf(values) as Kind,
          audience: audienceOf(values) as Audience,
          scope: { domains: domainsOf(values) },
        },
        sections: null,
      },
    };
  },
  send(prepared) {
    if (!isLeadership(prepared)) return Promise.reject(new Error('Not a leadership report start'));
    return liveApi.POST('/api/v1/projects/{case_id}/leadership-report-intake', {
      params: { path: { case_id: prepared.caseId }, ...csrfHeader },
      body: prepared.leadership as never,
      signal: AbortSignal.timeout(START_TIMEOUT_MS),
    });
  },
  target: (name) => TARGETS[name],
};

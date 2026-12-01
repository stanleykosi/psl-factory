'use client';

// F-139: Log an engagement and connect planning. The served intake is a `oneOf`: start from the project's captured engagement
// (`capture_id`), or give the route and the source record (`route`, `evidence_id`, and for a won bid `rfp_disposition`). Which branch
// is drawn is the project's own `engagement-intake` read: a captured engagement is the only one the server accepts a start from.
// Nothing here decides a route: the choices and their words are the server's and the engagement panel's.
import { useCallback, useEffect, useId, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { Button, Select } from '@/components';
import { ROUTES, proofLabel, type EngagementIntake } from '@/features/engagement/model';

import { TextControl } from '../engine/controls';
import type { LineOption } from '../types';
import { RecordPicker, type OptionSource } from '../RecordPicker';
import type { FieldValue } from '../intake';
import { referenceOf } from '../engine/schema';
import type { LineForm, LineFormProps } from './index';

export const ENGAGEMENT_KEY = 'engagement/v1';
export const NO_SOURCES = 'No source records on this project to start from yet.';
export const NO_WON_BIDS = 'No won bids on this project yet.';
const LOAD_FAILED = 'We couldn’t load this project’s engagement records.';
const ROUTE_CHOICES = ['A', 'B', 'C'];

const textOf = (value: unknown) => (typeof value === 'string' ? value.trim() : '');
const optionOf = (value: FieldValue | undefined) => (value && typeof value === 'object' && 'value' in value ? (value as LineOption) : undefined);
const idOf = (option: LineOption | undefined) => (option ? Number.parseInt(option.value, 10) : null);
const ROUTE_OPTIONS = ROUTE_CHOICES.map((value) => ({ value, label: ROUTES[value] ?? `Route ${value}` }));
const WON_LABEL = 'Won bid decision';

type Read = { status: 'loading' } | { status: 'error' } | { status: 'ready'; data: EngagementIntake };

const capture = (data: EngagementIntake): LineOption | undefined =>
  data.capture ? ({ value: String(data.capture.id), label: `${ROUTES[data.capture.route] ?? `Route ${data.capture.route}`} · ${data.capture.reference}` } as LineOption) : undefined;

function Fields({ values, setValue, errors, readOnly, caseId, line, onRevision }: LineFormProps) {
  const [read, setRead] = useState<Read>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const labelIds = useId();
  const reference = referenceOf(line.request_schema);

  useEffect(() => {
    if (!caseId) return undefined;
    let current = true;
    // One read per project: the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setRead({ status: 'loading' });
    call(liveApi.GET('/api/v1/projects/{case_id}/engagement-intake', { params: { path: { case_id: caseId } } })).then(
      (data) => {
        if (!current) return;
        setRead({ status: 'ready', data });
        onRevision(data.revision);
        setValue('capture', capture(data));
      },
      () => current && setRead({ status: 'error' }),
    );
    return () => {
      current = false;
    };
    // `setValue` and `onRevision` are the shell's, stable for one drawer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, attempt]);

  const sources = useCallback<OptionSource>(
    async (q, cursor) => {
      if (read.status !== 'ready') return { items: [] };
      // The first page is the one already read; later pages ask for the ones before the last row.
      const page = cursor ? await call(liveApi.GET('/api/v1/projects/{case_id}/engagement-intake', { params: { path: { case_id: caseId! }, query: { before: Number.parseInt(cursor, 10) } } })) : read.data;
      const needle = q.trim().toLowerCase();
      const items = page.sources.map((p) => ({ value: String(p.id), label: proofLabel(p) }) as LineOption).filter((o) => o.label.toLowerCase().includes(needle));
      return { items, next_cursor: page.next_before === null ? undefined : String(page.next_before) };
    },
    [caseId, read],
  );
  const won = useCallback<OptionSource>(
    async () => ({ items: read.status === 'ready' ? read.data.won_dispositions.map((id) => ({ value: String(id), label: `Won bid decision #${id}` }) as LineOption) : [] }),
    [read],
  );

  const referenceControl = reference && <TextControl name="reference" label="Reference" required maxLength={reference.maxLength} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />;
  if (!caseId) return referenceControl || null;
  if (read.status === 'loading') return <p className="psl-hint">Loading…</p>;
  if (read.status === 'error') {
    return (
      <p className="psl-error">
        {LOAD_FAILED}{' '}
        <Button kind="text" size="sm" onClick={() => setAttempt((n) => n + 1)}>
          Try again
        </Button>
      </p>
    );
  }
  const captured = optionOf(values.capture);
  const chosenRoute = typeof values.route === 'string' ? values.route : undefined;
  return (
    <>
      {captured ? (
        <div className="psl-field sw-field" data-field="capture" id="sw-field-capture" tabIndex={-1}>
          <span className="psl-label" id={`${labelIds}-capture`}>
            Engagement on this project
          </span>
          <span className="psl-input sw-display" aria-labelledby={`${labelIds}-capture`}>
            {captured.label}
          </span>
          <span className="psl-hint">This project already has its engagement recorded; the work starts from it.</span>
          {errors.capture && <span className="psl-error">{errors.capture}</span>}
        </div>
      ) : (
        <>
          <div className="psl-field sw-field" data-field="route" id="sw-field-route" tabIndex={-1}>
            <Select label="Route" options={ROUTE_OPTIONS} value={chosenRoute} placeholder="Choose…" disabled={readOnly} error={errors.route} onChange={(next) => setValue('route', next || undefined)} />
          </div>
          <div className="psl-field sw-field" data-field="source" id="sw-field-source" tabIndex={-1}>
            <span className="psl-label" id={`${labelIds}-source`}>
              Source record
            </span>
            <RecordPicker
              lineKey={ENGAGEMENT_KEY}
              field={{ name: 'source', label: 'Source record', type: 'record', required: true } as never}
              parent={undefined}
              value={optionOf(values.source)}
              onChange={(option) => setValue('source', option && !Array.isArray(option) && 'value' in option ? option : undefined)}
              disabled={readOnly}
              labelId={`${labelIds}-source`}
              describedBy={undefined}
              invalid={errors.source !== undefined}
              source={sources}
              emptyText={NO_SOURCES}
            />
            {errors.source && <span className="psl-error">{errors.source}</span>}
          </div>
          {chosenRoute === 'A' && (
            <div className="psl-field sw-field" data-field="rfp_disposition" id="sw-field-rfp_disposition" tabIndex={-1}>
              <span className="psl-label" id={`${labelIds}-won`}>
                {WON_LABEL} (optional)
              </span>
              <RecordPicker
                lineKey={ENGAGEMENT_KEY}
                field={{ name: 'rfp_disposition', label: WON_LABEL, type: 'record', required: false } as never}
                parent={undefined}
                value={optionOf(values.rfp_disposition)}
                onChange={(option) => setValue('rfp_disposition', option && !Array.isArray(option) && 'value' in option ? option : undefined)}
                disabled={readOnly}
                labelId={`${labelIds}-won`}
                describedBy={undefined}
                invalid={errors.rfp_disposition !== undefined}
                source={won}
                emptyText={NO_WON_BIDS}
              />
              {errors.rfp_disposition && <span className="psl-error">{errors.rfp_disposition}</span>}
            </div>
          )}
        </>
      )}
      {referenceControl}
    </>
  );
}

const TARGETS: Record<string, string> = {
  case_id: 'project',
  case_revision: 'project',
  line: 'general',
  idempotency_key: 'general',
  reference: 'reference',
  'intake.capture_id': 'capture',
  'intake.route': 'route',
  'intake.evidence_id': 'source',
  'intake.rfp_disposition': 'rfp_disposition',
  capture_id: 'capture',
  route: 'route',
  evidence_id: 'source',
  rfp_disposition: 'rfp_disposition',
};

export const engagement: LineForm = {
  key: ENGAGEMENT_KEY,
  startLabel: 'Start engagement',
  drawerTitle: 'Log an engagement',
  projectBound: ['capture', 'route', 'source', 'rfp_disposition'],
  Form: Fields,
  missing(values, line) {
    const out = [];
    if (!optionOf(values.capture)) {
      if (typeof values.route !== 'string') out.push({ name: 'route', label: 'Route' });
      if (!optionOf(values.source)) out.push({ name: 'source', label: 'Source record' });
    }
    if (line && referenceOf(line.request_schema) && !textOf(values.reference)) out.push({ name: 'reference', label: 'Reference' });
    return out;
  },
  buildBody(values, ctx, line) {
    const captured = optionOf(values.capture);
    const disposition = idOf(optionOf(values.rfp_disposition));
    const intake = captured
      ? { capture_id: idOf(captured) }
      : { route: values.route, evidence_id: idOf(optionOf(values.source)), ...(values.route === 'A' && disposition !== null ? { rfp_disposition: disposition } : {}) };
    return {
      line: ENGAGEMENT_KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake,
      ...(line && referenceOf(line.request_schema) ? { reference: textOf(values.reference) } : {}),
    } as never;
  },
  // Drawn only for the served shape it was built from: the captured branch and the route branch.
  available: (line) => ['capture_id', 'route', 'evidence_id'].every((name) => JSON.stringify(line.request_schema).includes(`"${name}"`)),
  target: (name) => TARGETS[name],
};

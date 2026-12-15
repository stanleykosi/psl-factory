'use client';

// SCR-04 "Choose a line": /lines controls access. When Finance reporting is available, expose the outputs
// and invoice actions once. Supporting operations remain available through their own authorised workflows.
// On the phone (SCR-04-mobile-lines) the sheet shows the count in its head and the titles only, with no search.
import Link from 'next/link';
import { useId, useMemo, useState } from 'react';

import { AgentAvatar, Button, Callout, Loading, RadioGroup, SearchField, Skeleton, VisuallyHidden } from '@/components';
import { safeHref } from '@/features/work-item/live/model';
import { SignedOutState } from '@/shell/FrameStates';

import { DrawerFrame, useWide } from './DrawerFrame';
import { startLineTitle, UNAVAILABLE_LINK, UNAVAILABLE_NOTE } from './labels';
import { lineFormFor, ownLineFor } from './lines';
import type { Line } from './types';
import type { LinesState } from './useStartWork';
import type { Kind } from '@/features/finance/reports/service';

type Props = {
  state: LinesState;
  onRetry: () => void;
  onNext: (line: Line) => void;
  onReport?: (kind: Kind | 'payments', title: string) => void;
  onClose: () => void;
  pathname: string;
};

function AssistantLink({ finance, onClose }: { finance: boolean; onClose: () => void }) {
  return (
    <Link href="/assistant" className="psl-callout psl-callout--info sw-tola" onClick={onClose}>
      <AgentAvatar agent={finance ? 'chidi' : 'tola'} size={32} />
      <span>
        <strong>Not sure which line?</strong> Describe it to {finance ? 'Chidi' : 'Tola'}
      </span>
    </Link>
  );
}

function LoadingLines() {
  return (
    <div className="sw-loading">
      <Skeleton widths={[90, 70, 80]} />
      <Loading>Loading…</Loading>
    </div>
  );
}


/** Startable: the contract lets the API start it and a form is registered for it, or the line owns its own submit (F-88). */
export const isStartable = (line: Line) => {
  if (ownLineFor(line.key) !== undefined) return true;
  const form = lineFormFor(line.key);
  // F-92: an engine form says whether the served schema is one it can fully build.
  return line.can_submit_via_api && form !== undefined && (form.available?.(line) ?? true);
};

function Unavailable({ line, wide }: { line: Line; wide: boolean }) {
  const candidate = safeHref(line.django_url);
  const href = candidate && !/^\/factory\//.test(candidate) ? candidate : null;
  return (
    <div className="psl-choice sw-unavailable" data-line={line.key}>
      <span>
        <strong>{startLineTitle(line)}</strong>
        {wide && line.description && <small>{line.description}</small>}
        <small className="sw-unavailable__note">
          {UNAVAILABLE_NOTE} {href ? <a href={href}>{UNAVAILABLE_LINK}</a> : null}
        </small>
      </span>
    </div>
  );
}

export function LineChooser({ state, onRetry, onNext, onReport, onClose, pathname }: Props) {
  const wide = useWide();
  const [q, setQ] = useState('');
  const [chosen, setChosen] = useState<string | null>(null);
  const countId = useId();
  const reports = state.status === 'ready' && onReport ? state.data.report_lines ?? [] : [];
  const finance = reports.length > 0;
  const items = useMemo(() => {
    if (state.status !== 'ready') return [];
    // HR-only sessions have their own payroll and staff-cost starts and no report choices.
    return finance ? state.data.items.filter(line => !line.key.startsWith('finance-')) : state.data.items;
  }, [finance, state]);
  const invoice = finance ? items.find(line => line.key === 'pmo-finance/v1' && isStartable(line)) : undefined;
  const shown = useMemo(() => {
    const needle = wide ? q.trim().toLowerCase() : '';
    return items.filter((line) => line !== invoice && `${startLineTitle(line)}\n${line.title}\n${line.description}`.toLowerCase().includes(needle));
  }, [items, invoice, q, wide]);
  // Runs of startable lines are one radio group each; an unavailable card sits between them where it was returned.
  const runs = useMemo(() => {
    const out: ({ kind: 'choose'; lines: Line[] } | { kind: 'unavailable'; line: Line })[] = [];
    for (const line of shown) {
      const last = out[out.length - 1];
      if (!isStartable(line)) out.push({ kind: 'unavailable', line });
      else if (last?.kind === 'choose') last.lines.push(line);
      else out.push({ kind: 'choose', lines: [line] });
    }
    return out;
  }, [shown]);
  const actions = finance ? [...reports,
    ...(invoice ? [{ kind:'invoice' as const, title:startLineTitle(invoice), description:'Bill on signing, at a completed milestone, from accepted usage or from an existing preparation.' }] : []),
    {kind:'payments' as const,title:'Review invoices and record payments',description:'Review a bill, send an approved invoice, match a payment or follow up on a balance.'},
  ] : [];
  const matching = actions.filter(r => !wide || (r.title+' '+r.description).toLowerCase().includes(q.trim().toLowerCase()));
  const actionKey = (kind: Kind | 'payments' | 'invoice') => kind === 'invoice' ? 'pmo-finance/v1' : 'report-'+kind;
  const selectedReport = matching.find(r => actionKey(r.kind) === chosen);
  const startable = shown.filter(isStartable).length + matching.length;
  const selected = selectedReport?.kind === 'invoice' ? invoice : shown.find((line) => line.key === chosen && isStartable(line));

  let body;
  if (state.status === 'loading') body = <LoadingLines />;
  else if (state.status === 'error') {
    const { error } = state;
    if (error.kind === 'unauthenticated') body = <SignedOutState pathname={pathname} />;
    else if (error.kind === 'forbidden' || error.kind === 'not_found') {
      body = (
        <Callout kind="problem">{error.message}</Callout>
      );
    } else {
      body = (
        <>
          <Callout kind="problem">We couldn&rsquo;t load your lines. Nothing was started.</Callout>
          <Button kind="secondary" className="sw-retry" onClick={onRetry}>
            Try again
          </Button>
        </>
      );
    }
  } else if (items.length === 0 && !actions.length) {
    body = (
      <>
        <p className="sw-plain">There are no lines you can start right now.</p>
        <AssistantLink finance={finance} onClose={onClose} />
      </>
    );
  } else {
    body = (
      <>
        {wide && (
          <>
            <SearchField label="Find a line" placeholder="Find a line…" value={q} onChange={value => { setQ(value); setChosen(null); }} />
            <span className="psl-drawer__eyebrow" id={countId}>
              LINES YOU CAN START · {startable}
            </span>
          </>
        )}
        {shown.length === 0 && !matching.length ? (
          <p className="sw-plain">{`No line matches "${q.trim()}".`}</p>
        ) : (
          <div role="group" aria-labelledby={countId} className="sw-lines">
            {!!matching.length && <RadioGroup
              className="sw-group" legend={<VisuallyHidden>Finance reports and invoices</VisuallyHidden>}
              name="start-line" cards value={chosen ?? undefined} onChange={setChosen}
              options={matching.map(r => ({ value: actionKey(r.kind), label: r.title, detail: wide ? r.description : undefined }))}
            />}
            {runs.map((run, at) =>
              run.kind === 'unavailable' ? (
                <Unavailable key={run.line.key} line={run.line} wide={wide} />
              ) : (
                <RadioGroup
                  key={`run-${at}`}
                  className="sw-group"
                  legend={<VisuallyHidden>Lines you can start</VisuallyHidden>}
                  name="start-line"
                  cards
                  value={chosen ?? undefined}
                  onChange={setChosen}
                  options={run.lines.map((line) => ({ value: line.key, label: startLineTitle(line), detail: wide ? line.description : undefined }))}
                />
              ),
            )}
          </div>
        )}
        <AssistantLink finance={finance} onClose={onClose} />
        {wide && !finance && <p className="psl-hint sw-plain">You only see lines your roles let you start. Ask your Lead if one is missing.</p>}
      </>
    );
  }

  return (
    <DrawerFrame
      eyebrow="START WORK"
      title="Choose a line"
      subline={
        wide ? (
          'Step 1 of 2'
        ) : state.status === 'ready' && (items.length > 0 || actions.length > 0) ? (
          <span id={countId}>Lines you can start · {startable}</span>
        ) : undefined
      }
      onClose={onClose}
      focusKey={`chooser-${state.status}`}
      footer={
        <>
          {wide && (
            <Button kind="secondary" className="sw-secondary" onClick={onClose}>
              Back
            </Button>
          )}
          <Button kind="start" className="sw-primary" disabled={!selected && !selectedReport}
            onClick={() => {
              if (selected) onNext(selected);
              else if (selectedReport && selectedReport.kind !== 'invoice') onReport?.(selectedReport.kind, selectedReport.title);
            }}>
            Next
          </Button>
        </>
      }
    >
      {body}
    </DrawerFrame>
  );
}

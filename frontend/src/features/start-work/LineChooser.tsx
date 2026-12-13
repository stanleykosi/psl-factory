'use client';

// SCR-04 "Choose a line": the lines `GET /lines` returned as bordered cards in the order returned, with a search on title
// and description. A line with a registered form and `can_submit_via_api` is a choice; any other is an "unavailable" card with a link to
// its full form. Nothing is added from roles.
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
  onReport?: (kind: Kind | 'payments' | 'activity' | 'close', title: string) => void;
  onClose: () => void;
  pathname: string;
};

function TolaLink({ onClose }: { onClose: () => void }) {
  return (
    <Link href="/assistant" className="psl-callout psl-callout--info sw-tola" onClick={onClose}>
      <AgentAvatar agent="tola" size={32} />
      <span>
        <strong>Not sure which line?</strong> Describe it to Tola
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
  const items = useMemo(() => (state.status === 'ready' ? state.data.items : []), [state]);
  const shown = useMemo(() => {
    const needle = wide ? q.trim().toLowerCase() : '';
    return items.filter((line) => `${startLineTitle(line)}\n${line.title}\n${line.description}`.toLowerCase().includes(needle));
  }, [items, q, wide]);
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
  const reports = state.status === 'ready' && onReport ? state.data.report_lines ?? [] : [];
  const actions = reports.length ? [...reports,
    {kind:'payments' as const,title:'Review invoices and record payments',description:'Match a receipt or follow up on an issued invoice.'},
    {kind:'activity' as const,title:'Record service activity',description:'Prepare a customer fee calculation for review.'},
    {kind:'close' as const,title:'Run month-end checks',description:'Review the month’s outstanding work and payments.'},
  ] : [];
  const matching = actions.filter(r => !wide || (r.title+' '+r.description).toLowerCase().includes(q.trim().toLowerCase()));
  const selectedReport = matching.find(r => 'report-'+r.kind === chosen);
  const startable = useMemo(() => items.filter(isStartable).length, [items]) + actions.length;
  const selected = items.find((line) => line.key === chosen && isStartable(line));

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
        <TolaLink onClose={onClose} />
      </>
    );
  } else {
    body = (
      <>
        {wide && (
          <>
            <SearchField label="Find a line" placeholder="Find a line…" value={q} onChange={setQ} />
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
              className="sw-group" legend={<VisuallyHidden>Finance reports</VisuallyHidden>}
              name="start-line" cards value={chosen ?? undefined} onChange={setChosen}
              options={matching.map(r => ({ value: 'report-'+r.kind, label: r.title, detail: wide ? r.description : undefined }))}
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
        <TolaLink onClose={onClose} />
        {wide && <p className="psl-hint sw-plain">You only see lines your roles let you start. Ask your Lead if one is missing.</p>}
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
            onClick={() => selectedReport ? onReport?.(selectedReport.kind, selectedReport.title) : selected && onNext(selected)}>
            Next
          </Button>
        </>
      }
    >
      {body}
    </DrawerFrame>
  );
}

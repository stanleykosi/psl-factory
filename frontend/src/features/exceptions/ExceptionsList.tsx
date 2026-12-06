'use client';

// SCR-10 All exceptions list, from the live work list (queue=exceptions) only. Read-only: search, the line and state
// filters and Show more narrow or page the list, and each row links to its work item, where any action lives. The server
// filters by access (INV-ACCESS); this component shows exactly the rows it is sent and never reads roles.
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useState } from 'react';

import { Button, EmptyState, formatDayTime, ListToolbar, PageTitle, SampleLabel, ShowMore, Table, Tag, useIsPhone, type Column, type ShowMoreProps, PageGate } from '@/components';
import { STATE_KEYS } from '@/features/my-work/model';
import { countText, ListFilter, listPaging, lineTitle, ownerText, stateTag, useWorkList, WorkListError, WorkListLoading, WorkListNotes, workHref, type WorkLine, type WorkListRow } from '@/features/work-list';
import { RowStations } from '@/features/work-list/RowStations';

import './exceptions.css';

const CAPTION = 'Exceptions, in the order the factory reports them';

function RowTag({ row }: { row: WorkListRow }) {
  const { text, tone } = stateTag(row.state);
  return <Tag tone={tone}>{text}</Tag>;
}

/** "Since 11:02" where the server recorded when the exception began; otherwise the honest "Last updated". */
const Since = ({ row }: { row: WorkListRow }) => (
  <time className="exc-since" dateTime={row.exception_started_at ?? row.updated_at}>
    {row.exception_started_at ? `Since ${formatDayTime(row.exception_started_at)}` : `Last updated ${formatDayTime(row.updated_at)}`}
  </time>
);

/** "Line title · REFERENCE"; the reference is left out when the row has none. */
function Kind({ row, lines }: { row: WorkListRow; lines: WorkLine[] }) {
  return (
    <span className="exc-kind">
      {lineTitle(lines, row.line)}
      {row.reference && (
        <>
          {' · '}
          <span className="psl-mono">{row.reference}</span>
        </>
      )}
    </span>
  );
}

/** What is being done: the recorded next step, else the status in the backend's words. */
const doing = (row: WorkListRow) => row.exception_next_step ?? row.status_label;

/** Desktop (SCR-10-desktop): the tag with when it began beneath, the work with its kind and reference, what is being done, who acts. */
function ExceptionsTable({ rows, lines, paging }: { rows: WorkListRow[]; lines: WorkLine[]; paging: ShowMoreProps }) {
  const columns: Column<WorkListRow>[] = [
    {
      key: 'what',
      header: 'WHAT HAPPENED',
      cell: (row) => (
        <>
          <RowTag row={row} />
          <Since row={row} />
        </>
      ),
    },
    {
      key: 'work',
      header: 'WORK',
      cell: (row) => (
        <>
          <Link className="exc-title" href={workHref(row.id)}>
            {row.title}
          </Link>
          <Kind row={row} lines={lines} />
          {row.sample && <SampleLabel />}
        </>
      ),
    },
    {
      key: 'doing',
      header: 'WHAT’S BEING DONE',
      cell: (row) => (
        <>
          <span className="exc-doing">{doing(row)}</span>
          <RowStations row={row} className="exc-stations" />
        </>
      ),
    },
    { key: 'who', header: 'WHO ACTS', cell: (row) => <span className="exc-who">{ownerText(row.owner)}</span> },
  ];
  return <Table className="exc-tablewrap" caption={CAPTION} columns={columns} rows={rows} rowKey={(row) => String(row.id)} empty="No exceptions right now." paging={paging} />;
}

/** Phone (SCR-10-mobile): separate outlined cards (tag, title, what's being done); the title link covers the whole card. */
function ExceptionsCards({ rows, lines }: { rows: WorkListRow[]; lines: WorkLine[] }) {
  return (
    <ul className="exc-cards" aria-label={CAPTION}>
      {rows.map((row) => (
        <li key={row.id} className="exc-card">
          <RowTag row={row} />
          <Link className="exc-title" href={workHref(row.id)}>
            {row.title}
          </Link>
          <Kind row={row} lines={lines} />
          {row.sample && <SampleLabel />}
          <span className="exc-doing">{doing(row)}</span>
          <RowStations row={row} className="exc-stations" />
          <span className="exc-doing">
            {ownerText(row.owner)} · <Since row={row} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function ExceptionsListBody() {
  const { state, filters, setFilters, retry, loadMore } = useWorkList({ queue: 'exceptions', limit: 10 });
  const pathname = usePathname() ?? '/exceptions';
  const phone = useIsPhone();
  const [filterOpen, setFilterOpen] = useState(false);

  // Search: the box keeps what the person typed; the request takes the settled search (SearchField's pause).
  const [text, setText] = useState('');
  const applySearch = (value: string) => {
    const q = value.trim() || undefined;
    setFilters((f) => (f.q === q ? f : { ...f, q }));
  };
  const clearAll = () => {
    setText('');
    setFilters((f) => ({ limit: f.limit }));
  };
  const narrowed = Boolean(filters.q || filters.line || filters.state);
  const ready = state.status === 'ready' ? state : null;
  const paging = ready && listPaging(ready, filters.limit, () => void loadMore(), (limit) => setFilters((f) => ({ ...f, limit })));

  let body;
  if (state.status === 'error') {
    body = <WorkListError error={state.error} pathname={pathname} what="the exceptions" onRetry={() => void retry()} />;
  } else if (state.status === 'loading') {
    body = <WorkListLoading>Loading exceptions…</WorkListLoading>;
  } else if (state.items.length === 0 && state.more === 'done') {
    body = narrowed ? (
      <EmptyState level={2} title="No exceptions match your search." className="wl-empty" action={<p><Button kind="secondary" onClick={clearAll}>Clear search</Button></p>}>
        Try other words or filters, or clear them to see every exception.
      </EmptyState>
    ) : (
      <EmptyState level={2} title="No exceptions right now." className="wl-empty">
        Everything is moving or verified.
      </EmptyState>
    );
  } else {
    body = (
      <>
        {state.items.length === 0 ? <ShowMore solo {...paging!} /> : phone ? <><ExceptionsCards rows={state.items} lines={state.lines} /><ShowMore solo {...paging!} /></> : <ExceptionsTable rows={state.items} lines={state.lines} paging={paging!} />}
        <WorkListNotes coverage={state.coverage} asOf={state.asOf} />
        <p className="exc-footer">
          The factory never resends after an unknown outcome until it has checked for a receipt. Nothing here is lost;
          each item resumes where it stopped.
        </p>
      </>
    );
  }

  const lineChip = ready?.lineOptions.find((line) => line.key === filters.line);
  const chips = [
    ...(filters.line ? [{ key: 'line', name: 'Line', value: lineChip?.title ?? filters.line, onRemove: () => setFilters((f) => ({ ...f, line: undefined })) }] : []),
    ...(filters.state ? [{ key: 'state', name: 'State', value: stateTag(filters.state).text, onRemove: () => setFilters((f) => ({ ...f, state: undefined })) }] : []),
  ];
  return (
    <div className="exc-page">
      <header className="exc-header">
        <PageTitle>All exceptions</PageTitle>
        {phone && (
          // The board draws "← Queue" in the phone top bar, which the app frame owns; until it does, it sits here.
          <Link className="exc-back" href="/my-work">
            ← Queue
          </Link>
        )}
        {!phone && (
          <p className="exc-intro">
            Everyone&rsquo;s work that can&rsquo;t move on by itself, across every line you can see: an outcome we
            couldn&rsquo;t confirm, a missing owner or rule, or a check that failed.
          </p>
        )}
      </header>
      {state.status !== 'error' && (
        <div role="search">
          <ListToolbar
            className="exc-toolbar"
            search={{ label: 'Search', placeholder: 'Search exceptions', value: text, onChange: setText, onSearch: applySearch }}
            filterCount={chips.length}
            filterOpen={filterOpen}
            onFilterToggle={() => setFilterOpen((open) => !open)}
            filterPanel={
              <ListFilter
                lines={ready?.lineOptions ?? []}
                applied={{ line: filters.line, state: filters.state }}
                states={STATE_KEYS}
                onApply={({ line, state: rowState }) => {
                  setFilterOpen(false);
                  setFilters((f) => ({ ...f, line, state: rowState }));
                }}
                onClose={() => setFilterOpen(false)}
              />
            }
            resultText={ready && !(ready.items.length === 0 && ready.more === 'done') ? countText(ready.items.length, ready.more !== 'done', ready.total, ready.totalComplete, 'OPEN') : ''}
            chips={chips}
            onClearAll={clearAll}
          />
        </div>
      )}
      {body}
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function ExceptionsList() {
  return <PageGate><ExceptionsListBody /></PageGate>;
}

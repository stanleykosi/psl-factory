'use client';

// SCR-14 Verified outputs, from the live work list (queue=verified) only. Read-only: search, the line filter and
// Show more narrow or page the list; each title links to its work item and "Open output" opens the output the row
// names. The server filters by access (INV-ACCESS); this component shows what it is sent and never reads roles.
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useState } from 'react';

import { Button, EmptyState, formatDayTime, ListToolbar, PageTitle, SampleLabel, ShowMore, Table, Tag, UNKNOWN, useIsPhone, type Column, type ShowMoreProps, PageGate } from '@/components';
import { countText, ListFilter, listPaging, lineTitle, ownerText, recentMonths, stateTag, useWorkList, WorkListError, WorkListLoading, WorkListNotes, workHref, type WorkLine, type WorkListRow } from '@/features/work-list';
import { RowStations } from '@/features/work-list/RowStations';

import './verified.css';

const CAPTION = 'Verified outputs, in the order the factory reports them';
const NO_OUTPUT = 'No output file is attached. Open the item for its records.';

/** Only a web address opens in a new tab. */
function openable(url: string): string | null {
  try {
    const parsed = new URL(url, window.location.origin);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : null;
  } catch {
    return null;
  }
}

/** The proof: "Open output" opens the output or receipt the row names (`queue_output_url`); a row without one says so. */
function Proof({ row }: { row: WorkListRow }) {
  const href = row.queue_output_url ? openable(row.queue_output_url) : null;
  if (href === null) return <span className="ver-note">{NO_OUTPUT}</span>;
  return (
    <Button kind="secondary" size="sm" onClick={() => window.open(href, '_blank', 'noopener,noreferrer')}>
      Open output
    </Button>
  );
}

/** "Line title · REFERENCE"; the reference is left out when the row has none. */
function Kind({ row, lines }: { row: WorkListRow; lines: WorkLine[] }) {
  return (
    <span className="ver-meta">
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

/** The VERIFIED tag with the recorded verification time beneath it; a row with no recorded time says "Unknown". */
function VerifiedAt({ row }: { row: WorkListRow }) {
  const { text, tone } = stateTag(row.state);
  return (
    <>
      <Tag tone={tone}>{text}</Tag>
      {row.verified_at ? (
        <time className="ver-at" dateTime={row.verified_at}>
          {formatDayTime(row.verified_at)}
        </time>
      ) : (
        <span className="ver-at">{UNKNOWN}</span>
      )}
    </>
  );
}

/** Desktop (SCR-14-desktop): output with its kind and reference, the stations, the proof and when it was verified. */
function VerifiedTable({ rows, lines, paging }: { rows: WorkListRow[]; lines: WorkLine[]; paging: ShowMoreProps }) {
  const columns: Column<WorkListRow>[] = [
    {
      key: 'output',
      header: 'OUTPUT',
      cell: (row) => (
        <>
          <Link className="ver-title" href={workHref(row.id)}>
            {row.title}
          </Link>
          <Kind row={row} lines={lines} />
          {row.sample && <SampleLabel />}
        </>
      ),
    },
    { key: 'stations', header: 'STATIONS', cell: (row) => <RowStations row={row} className="ver-stations" /> },
    { key: 'owner', header: 'OWNER', cell: (row) => ownerText(row.owner) },
    { key: 'proof', header: 'PROOF', cell: (row) => <Proof row={row} /> },
    { key: 'verified', header: 'VERIFIED', cell: (row) => <VerifiedAt row={row} /> },
  ];
  return <Table className="ver-tablewrap" caption={CAPTION} columns={columns} rows={rows} rowKey={(row) => String(row.id)} empty="Nothing has been verified yet." paging={paging} />;
}

/** Phone (SCR-14-mobile): separate outlined cards; the title link covers the card, the proof sits above it. */
function VerifiedCards({ rows, lines }: { rows: WorkListRow[]; lines: WorkLine[] }) {
  return (
    <ul className="ver-cards" aria-label={CAPTION}>
      {rows.map((row) => (
        <li key={row.id} className="ver-card">
          <Link className="ver-title" href={workHref(row.id)}>
            {row.title}
          </Link>
          <Kind row={row} lines={lines} />
          {row.sample && <SampleLabel />}
          <RowStations row={row} className="ver-stations" />
          <span className="ver-meta">{ownerText(row.owner)}</span>
          <VerifiedAt row={row} />
          <div className="ver-open">
            <Proof row={row} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function VerifiedListBody() {
  const { state, filters, setFilters, retry, loadMore } = useWorkList({ queue: 'verified', limit: 10 });
  const pathname = usePathname() ?? '/verified';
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
  const narrowed = Boolean(filters.q || filters.line || filters.verifiedMonth);

  const ready = state.status === 'ready' ? state : null;
  const months = recentMonths(ready?.asOf ?? new Date().toISOString());
  const paging = ready && listPaging(ready, filters.limit, () => void loadMore(), (limit) => setFilters((f) => ({ ...f, limit })));

  let body;
  if (state.status === 'error') {
    body = <WorkListError error={state.error} pathname={pathname} what="the verified outputs" onRetry={() => void retry()} />;
  } else if (state.status === 'loading') {
    body = <WorkListLoading>Loading verified outputs…</WorkListLoading>;
  } else if (state.items.length === 0 && state.more === 'done') {
    body = narrowed ? (
      <EmptyState level={2} title="No verified outputs match your search." className="wl-empty" action={<p><Button kind="secondary" onClick={clearAll}>Clear search</Button></p>}>
        Try other words or filters, or clear them to see every verified output.
      </EmptyState>
    ) : (
      <EmptyState level={2} title="Nothing has been verified yet." className="wl-empty">
        Outputs appear here once the factory has verified them.
      </EmptyState>
    );
  } else {
    body = (
      <>
        {state.items.length === 0 ? <ShowMore solo {...paging!} /> : phone ? <><VerifiedCards rows={state.items} lines={state.lines} /><ShowMore solo {...paging!} /></> : <VerifiedTable rows={state.items} lines={state.lines} paging={paging!} />}
        <WorkListNotes coverage={state.coverage} asOf={state.asOf} />
      </>
    );
  }

  const lineChip = ready?.lineOptions.find((line) => line.key === filters.line);
  const monthChip = months.find((month) => month.value === filters.verifiedMonth);
  const chips = [
    ...(filters.line ? [{ key: 'line', name: 'Line', value: lineChip?.title ?? filters.line, onRemove: () => setFilters((f) => ({ ...f, line: undefined })) }] : []),
    ...(filters.verifiedMonth ? [{ key: 'month', name: 'Verified', value: monthChip?.label ?? filters.verifiedMonth, onRemove: () => setFilters((f) => ({ ...f, verifiedMonth: undefined })) }] : []),
  ];
  return (
    <div className="ver-page">
      <header className="ver-header">
        <PageTitle>Verified outputs</PageTitle>
      </header>
      {state.status !== 'error' && (
        <div role="search">
          <ListToolbar
            className="ver-toolbar"
            search={{ label: 'Search', placeholder: 'Search verified work, client or reference', value: text, onChange: setText, onSearch: applySearch }}
            filterCount={chips.length}
            filterOpen={filterOpen}
            onFilterToggle={() => setFilterOpen((open) => !open)}
            filterPanel={
              <ListFilter
                lines={ready?.lineOptions ?? []}
                applied={{ line: filters.line, verifiedMonth: filters.verifiedMonth }}
                months={months}
                onApply={({ line, verifiedMonth }) => {
                  setFilterOpen(false);
                  setFilters((f) => ({ ...f, line, verifiedMonth }));
                }}
                onClose={() => setFilterOpen(false)}
              />
            }
            resultText={ready && !(ready.items.length === 0 && ready.more === 'done') ? countText(ready.items.length, ready.more !== 'done', ready.total, ready.totalComplete, 'VERIFIED') : ''}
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
export function VerifiedList() {
  return <PageGate><VerifiedListBody /></PageGate>;
}

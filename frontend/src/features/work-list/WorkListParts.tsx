'use client';

// The parts every screen on the live work list draws the same way: the line filter, the error states and the footer
// (the paging footer and the coverage notes).
import { useState } from 'react';

import type { ApiError } from '@/api/errors';
import { EmptyState, FilterPanel, GateSlot, Loading, RadioGroup, Select, Skeleton, DEFAULT_PAGE_SIZE, PAGE_SIZES, type PageSize, type ShowMoreProps } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';
import { WorkErrorCard } from '@/features/work-item/WorkItemStates';

import { coverageNotes } from './coverage';
import { asLineKey, stateTag } from './labels';
import type { LineKey, MoreState, WorkCoverage, WorkLimit, WorkLine, WorkState } from './types';

import './work-list.css';

const ALL_LINES = '';

/** What the filter panel edits: the line, and where the screen offers them a state or a verification month. */
export type ListFilters = { line?: LineKey; state?: WorkState; verifiedMonth?: string };
export type MonthChoice = { value: string; label: string };

/** CMP-22 filter panel: the line, then a state and/or a verified month where the screen passes the choices. It edits a draft and only "Show results" applies it. */
export function ListFilter({ lines, applied, states, months, onApply, onClose }: { lines: WorkLine[]; applied: ListFilters; states?: WorkState[]; months?: MonthChoice[]; onApply: (filters: ListFilters) => void; onClose: () => void }) {
  const [draft, setDraft] = useState<ListFilters>(applied);
  return (
    <FilterPanel applyLabel="Show results" onApply={() => onApply(draft)} onClear={() => setDraft({})} onClose={onClose}>
      <RadioGroup
        legend="Line"
        name="work-line"
        value={draft.line ?? ALL_LINES}
        onChange={(value) => setDraft({ ...draft, line: value === ALL_LINES ? undefined : asLineKey(value) })}
        options={[{ value: ALL_LINES, label: 'All lines' }, ...lines.map((line) => ({ value: line.key, label: line.title }))]}
      />
      {states && (
        <Select
          label="State"
          placeholder="Any state"
          value={draft.state ?? ''}
          onChange={(value) => setDraft({ ...draft, state: (value || undefined) as WorkState | undefined })}
          options={[{ value: '', label: 'Any state' }, ...states.map((key) => ({ value: key, label: stateTag(key).text }))]}
        />
      )}
      {months && (
        <Select
          label="Verified"
          placeholder="Any time"
          value={draft.verifiedMonth ?? ''}
          onChange={(value) => setDraft({ ...draft, verifiedMonth: value || undefined })}
          options={[{ value: '', label: 'Any time' }, ...months]}
        />
      )}
    </FilterPanel>
  );
}

/** The frame's loading look, with this list's own words ("Loading verified outputs…"). */
export function WorkListLoading({ children }: { children: string }) {
  return (
    <div className="shell-loading">
      <GateSlot />
      <Skeleton widths={[90, 70, 80]} />
      <Loading>{children}</Loading>
    </div>
  );
}

/** 401 signs out, 403 is a closed list (no retry), anything else is the error card with Try again. */
export function WorkListError({ error, pathname, what, onRetry }: { error: ApiError; pathname: string; what: string; onRetry: () => void }) {
  if (error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
  if (error.kind === 'forbidden') return <EmptyState level={2} title="This list isn’t open to your role." className="wl-empty">Nothing is shown here for your account.</EmptyState>;
  return <WorkErrorCard message={`We couldn’t load ${what}. Your work is safe; nothing was changed.`} error={error} onRetry={onRetry} />;
}

/** The rows-per-page footer's props for a ready list: the server's total only when it marks it complete, "Keep looking" after empty pages. */
export function listPaging(ready: { items: unknown[]; more: MoreState; total: number | null; totalComplete: boolean }, limit: WorkLimit | undefined, onMore: () => void, onSize: (size: PageSize) => void): ShowMoreProps {
  return {
    shown: ready.items.length,
    total: ready.totalComplete && ready.total !== null ? ready.total : undefined,
    hasMore: ready.more !== 'done',
    busy: ready.more === 'loading',
    failed: ready.more === 'failed',
    onMore,
    size: PAGE_SIZES.find((n) => n === limit) ?? DEFAULT_PAGE_SIZE,
    onSize,
    moreLabel: ready.more === 'keep-looking' ? 'Keep looking' : undefined,
  };
}

/** Under the list: the quiet coverage lines (as of, may be incomplete, still being checked). */
export function WorkListNotes({ coverage, asOf }: { coverage: WorkCoverage; asOf: string }) {
  return (
    <div className="wl-footer">
      {coverageNotes(coverage, asOf).map((note) => (
        <p key={note} className="wl-note">
          {note}
        </p>
      ))}
    </div>
  );
}

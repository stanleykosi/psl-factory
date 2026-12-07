'use client';
// 7 Dec 2026 (STATION-f-sow, STATION-f-sowreview): the twelve sections of PSL's SOW layout as one openable list. The SOW station draws it with
// the PM's own fields in the first three sections; the SOW review draws the same sections read only, so the PMO Lead checks the exact SOW without the PDF.
import type { ReactNode } from 'react';

import { Button, Icon, TextArea, TextField } from '@/components';

import type { OverviewForm, SowRead, Titled } from './sow';

export type SowSection = { title: string; who: string; body: ReactNode };

function TitledList({ title, one, rows, onChange }: { title: string; one: string; rows: Titled[]; onChange: (rows: Titled[]) => void }) {
  const set = (n: number, change: Partial<Titled>) => onChange(rows.map((row, i) => (i === n ? { ...row, ...change } : row)));
  return (
    <fieldset className="wr-block">
      <legend className="wr-head">{title}</legend>
      {rows.map((row, n) => (
        <div key={n} className="wr-block">
          <TextField label={`${n + 1}. Title`} value={row.title} maxLength={120} onChange={(e) => set(n, { title: e.target.value })} />
          <TextArea label={`${n + 1}. Description`} limit={400} value={row.description} onChange={(e) => set(n, { description: e.target.value })} />
          <div className="wr-buttons">
            <Button kind="text" onClick={() => onChange(rows.filter((_, i) => i !== n))}>{`Remove ${one} ${n + 1}`}</Button>
          </div>
        </div>
      ))}
      <div className="wr-buttons">
        <Button kind="secondary" onClick={() => onChange([...rows, { title: '', description: '' }])}>{`Add ${one}`}</Button>
      </div>
    </fieldset>
  );
}

const listOf = (rows: string[]) => (rows.length > 0 ? <ul className="sl-sec__list">{rows.map((r) => <li key={r}>{r}</li>)}</ul> : <p className="wr-hint">Nothing recorded yet.</p>);
const fromRecords = 'Written in PSL’s layout from the records confirmed at the earlier stations.';

/** The SOW station's own form: the PM's fields in the first three sections when `editable`. Without it the sections are read only (the SOW review). */
export type SowEdit = { overview: OverviewForm; setOverview: (form: OverviewForm) => void; drafted: boolean; editable: boolean };

/** `review`: the PMO Lead's read only view of the same sections (STATION-f-sowreview): every section is Tola's drafting, the first three the PM's own words when Tola did not write them. */
export function sowSections(d: SowRead, edit: SowEdit | null, review = false): SowSection[] {
  const overview = edit?.overview ?? { brief: d.overview?.brief ?? '', overview: d.overview?.overview ?? '', objectives: d.overview?.objectives ?? [] };
  const ed = edit?.editable ? edit : null;
  const drafted = edit ? edit.drafted : d.overview?.drafted_by_agent;
  const all: SowSection[] = [
    { title: 'Cover', who: drafted ? 'Tola drafted' : 'You write', body: ed ? <TextField label="One-line brief (cover)" value={overview.brief} maxLength={300} onChange={(e) => ed.setOverview({ ...ed.overview, brief: e.target.value })} /> : <p>{overview.brief || 'Not written yet.'}</p> },
    { title: 'Overview', who: drafted ? 'Tola drafted' : 'You write', body: ed ? <TextArea label="Project overview" limit={3000} value={ed.overview.overview} onChange={(e) => ed.setOverview({ ...ed.overview, overview: e.target.value })} /> : <p>{overview.overview || 'Not written yet.'}</p> },
    { title: 'Objectives', who: drafted ? 'Tola drafted' : 'You write', body: ed ? <TitledList title="Project objectives" one="objective" rows={ed.overview.objectives} onChange={(rows) => ed.setOverview({ ...ed.overview, objectives: rows })} /> : listOf(overview.objectives.map((o) => o.title)) },
    { title: 'Design deliverables', who: 'From the scope', body: listOf((d.scope?.design_deliverables ?? []).map((x) => x.title)) },
    { title: 'Development deliverables', who: 'From the scope', body: listOf((d.scope?.development_deliverables ?? []).map((x) => x.title)) },
    { title: 'Core modules', who: 'From the scope', body: listOf((d.scope?.modules ?? []).map((x) => x.title)) },
    { title: `Timeline${d.estimates?.indicative_weeks ? ` (${d.estimates.indicative_weeks} weeks)` : ''}`, who: 'From the estimate', body: listOf((d.estimates?.milestones ?? []).map((m) => `${m.name} · weeks ${m.start_week}–${m.end_week}`)) },
    { title: 'Pricing & billing', who: 'From the split', body: listOf((d.split?.billing_stages ?? []).map((x) => `${x.name} · ${x.percent}% · ${x.trigger}`)) },
    { title: 'Communication & governance', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
    { title: 'Out of scope', who: 'From the scope', body: listOf(d.scope?.out_of_scope ?? []) },
    { title: 'Client acknowledgement', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
    { title: 'Prepared by', who: 'PSL’s layout', body: <p className="wr-hint">{fromRecords}</p> },
  ];
  return review ? all.map((sec, n) => ({ ...sec, who: n < 3 && !drafted ? 'PM wrote' : 'Tola drafted' })) : all;
}

/** The openable list: each head is a button that opens its section; `open` holds the open positions. */
export function SowSectionList({ sections, open, onToggle }: { sections: SowSection[]; open: number[]; onToggle: (n: number) => void }) {
  return (
    <ol className="sl-secs" aria-label="Sections in PSL’s SOW layout">
      {sections.map((sec, n) => {
        const isOpen = open.includes(n);
        return (
          <li key={sec.title} className={isOpen ? 'sl-sec sl-sec--open' : 'sl-sec'}>
            {/* eslint-disable-next-line no-restricted-syntax -- the board's section head is one full-width disclosure row; the shared Button is a boxed control */}
            <button type="button" className="sl-sec__head" aria-expanded={isOpen} onClick={() => onToggle(n)}>
              <span className="sl-sec__num">{String(n + 1).padStart(2, '0')}</span>
              <strong>{sec.title}</strong>
              <span className="sl-row__gap" />
              <span className="sl-sec__who">{sec.who}</span>
              <Icon name="chev" />
            </button>
            {isOpen && <div className="sl-sec__body">{sec.body}</div>}
          </li>
        );
      })}
    </ol>
  );
}

export const toggled = (open: number[], n: number) => (open.includes(n) ? open.filter((x) => x !== n) : [...open, n]);

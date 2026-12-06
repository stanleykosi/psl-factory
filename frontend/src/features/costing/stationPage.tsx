'use client';

// 6 Dec 2026: the top of a work page on PSL's Costing line (GET /work/{id}/sow with psl_layout true). PSL's own stations
// (Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, Client signs) replace the generic five-step
// bar and the figures strip, and one card says the real next step for this reader with a button to its form. The server
// says where the line stands and what the reader does; this only draws it. Nothing here decides who may act.
import { useId, type ReactNode } from 'react';

import { Button, Callout, MiniStationBar, StationTrack, useIsPhone, type Station, type StationStatus } from '@/components';

import type { SowRead } from './sow';

export type PslPage = { stations: NonNullable<SowRead['stations']>; current: SowRead['current_station']; next: NonNullable<SowRead['next_step']>; closed: boolean };

/** The station page of a read, or null for a line that is not in PSL's layout (it keeps the generic top). */
export function pslPageOf(read: unknown): PslPage | null {
  const d = read as Partial<SowRead> | null;
  if (!d || d.psl_layout !== true || !d.next_step || !d.stations || d.stations.length === 0) return null;
  return { stations: d.stations, current: d.current_station ?? null, next: d.next_step, closed: d.closure != null };
}

/** The element a Next step button goes to: the form's own id (SowActions and the approvals form draw it). */
export const stationFormId = (target: string) => `station-${target}`;

// the panel that holds each station's form or its reference card; the scope, estimates, split, bid price and SOW forms are all the SOW panel's
const PANELS: Record<string, string> = { costing: 'project-rates', approvals: 'commercial-decisions' };

/** The panel to draw first, under the Next step: the one for the current station (none once the line is through). */
export const panelFor = (page: PslPage): string | null => (page.current ? (PANELS[page.current] ?? 'sow') : null);

function trackOf(page: PslPage): Station[] {
  return page.stations.map((s): Station => {
    if (s.status === 'done') return { name: s.label, status: 'done', text: 'Done' };
    if (s.status === 'todo') return { name: s.label, status: 'todo', text: 'Not yet' };
    const status: StationStatus = page.closed ? 'stopped' : page.next.for_you ? 'person' : 'waiting';
    return { name: s.label, status, text: page.closed ? 'Closed' : page.next.for_you ? 'Your turn' : 'In progress' };
  });
}

export function PslStationBar({ page }: { page: PslPage }) {
  const phone = useIsPhone();
  const track = trackOf(page);
  const at = Math.max(0, page.stations.findIndex((s) => s.status === 'current'));
  const finished = page.current === null;
  if (phone) {
    return (
      <section className="work-psltrack work-psltrack--mini" aria-label="Stations">
        <MiniStationBar stations={track.map((s) => s.status)} text={finished ? `All ${track.length} stations done` : `${at + 1} of ${track.length} · ${track[at].name}`} />
      </section>
    );
  }
  return (
    <section className="work-psltrack" aria-label="Stations">
      <StationTrack stations={track} label="Costing stations in order" />
    </section>
  );
}

/** Takes the reader to the form: scrolls it into view and puts the cursor in its first field. */
function jump(target: string) {
  const form = document.getElementById(stationFormId(target));
  if (!form) return;
  form.scrollIntoView({ behavior: 'smooth', block: 'start' });
  form.querySelector<HTMLElement>('input, textarea, select, button')?.focus({ preventScroll: true });
}

/** The one next step for this reader, in plain words, with a button to the right form. `more` is the More menu (the engine's own buttons). */
export function PslNextStep({ page, more }: { page: PslPage; more?: ReactNode }) {
  const id = useId();
  const { text, for_you, target, button } = page.next;
  return (
    <Callout kind={for_you ? 'warning' : 'info'} announce={false} icon={false} plain className="work-next work-nextstep">
      <div className="work-nextstep__body">
        <p id={id} className="work-nextstep__text">
          <strong>{for_you ? 'Your next step.' : 'Next step.'}</strong> {text}
        </p>
        {target && button && (
          <Button kind="primary" size="sm" aria-describedby={id} onClick={() => jump(target)}>
            {button}
          </Button>
        )}
      </div>
      {more && <div className="work-nextstep__more">{more}</div>}
    </Callout>
  );
}

'use client';

// 6 Dec 2026 ("Yes, all lines"): the top of every line's work page. The line's own stations replace the generic five-step bar
// and the figures strip, and one card says the real next step for this reader with a button to the right form or panel. The
// server says where the line stands and what the reader does (GET /work/{id}/tracking `line`; the Costing line's richer SOW read
// when it is in PSL's layout); this only draws it. Nothing here decides who may act. Phone: one line, "N of M · Name".
import { useId, type ReactNode } from 'react';

import { Button, Callout, MiniStationBar, StationTrack, useIsPhone, type Station, type StationStatus } from '@/components';
import type { LiveTracking } from '@/api/types';

type Read = NonNullable<LiveTracking['line']>;
export type LineStation = { key: string; label: string; status: 'done' | 'current' | 'todo' | 'skipped'; agent?: boolean };
export type LinePage = { stations: LineStation[]; current: string | null; next: Read['next_step']; closed: boolean };

/** The station page of a tracking read, or null when the line serves none (it keeps the generic top). */
export function linePageOf(tracking: LiveTracking | null): LinePage | null {
  const line = tracking?.line;
  if (!line || line.stations.length === 0) return null;
  return { stations: line.stations, current: line.current_station, next: line.next_step, closed: line.closed };
}

/** The element a Next step button goes to: a form's own id, or the panel's (PanelView draws it). */
export const stationFormId = (target: string) => `station-${target}`;

function trackOf(page: LinePage): Station[] {
  return page.stations.map((s): Station => {
    if (s.status === 'done') return { name: s.label, status: 'done', text: 'Done' };
    if (s.status === 'skipped') return { name: s.label, status: 'todo', text: 'Not on this path' };
    if (s.status === 'todo') return { name: s.label, status: 'todo', text: 'Not yet' };
    if (page.closed) return { name: s.label, status: 'stopped', text: 'Closed' };
    if (page.next.for_you) return { name: s.label, status: 'person', text: 'Your turn' };
    const status: StationStatus = s.agent ? 'agent' : 'waiting';
    return { name: s.label, status, text: s.agent ? 'Agent at work' : 'In progress' };
  });
}

export function LineStationBar({ page, label = 'Stations in order' }: { page: LinePage; label?: string }) {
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
      <StationTrack stations={track} label={label} />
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
export function LineNextStep({ page, more }: { page: LinePage; more?: ReactNode }) {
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

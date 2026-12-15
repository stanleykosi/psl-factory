// FL1 board 4: what changed since this person last looked at the month. The page keeps one small reading per workspace and
// month in this browser; when the next reading differs, the changed cards say "Just now", the header says "Updated" and
// "Before and now" lists each change. Nothing here is sent anywhere or decides anything; the server still says every state.
import { useEffect, useState } from 'react';

import type { Month } from './service';

type Hub = NonNullable<Month['hub']>;
type Reading = Record<string, { plain: string; full: string }>;
export type Change = { key: string; title: string; before: string; now: string };

const stored = (scope: string, period: string) => `psl.finance.hub.${scope}.${period}`;

function read(hub: Hub): Reading {
  const out: Reading = {};
  for (const item of [...hub.inputs, ...hub.reports]) {
    const plain = item.progress?.total ? `${item.progress.ready} of ${item.progress.total} inputs ready` : item.state_label;
    const by = item.finished?.by ? `, reviewed by ${item.finished.by}` : '';
    const waiting = item.progress?.total && item.holds.length ? `, waiting on ${item.holds.join(' and ')}` : '';
    out[item.key] = { plain, full: (item.progress?.total ? plain : item.state_label) + by + waiting };
  }
  return out;
}

export function compare(before: Reading, hub: Hub): Change[] {
  const now = read(hub);
  return [...hub.inputs, ...hub.reports].filter(i => before[i.key] && before[i.key].full !== now[i.key].full)
    .map(i => ({ key: i.key, title: i.title, before: before[i.key].plain, now: now[i.key].full }));
}

function stash(scope: string, period: string): Reading | undefined {
  try {
    const last = window.localStorage.getItem(stored(scope, period));
    return last ? JSON.parse(last) as Reading : undefined;
  } catch { return undefined; }
}

/** The changes since this browser last read this month, as it stood when the page opened; they stay while the page polls. */
export function useChanges(scope: string, period: string, hub: Hub | undefined): Change[] {
  const [opened] = useState(() => stash(scope, period));
  useEffect(() => {
    if (!hub) return;
    try { window.localStorage.setItem(stored(scope, period), JSON.stringify(read(hub))); } catch { /* storage unavailable: no comparison */ }
  }, [scope, period, hub]);
  return opened && hub ? compare(opened, hub) : [];
}

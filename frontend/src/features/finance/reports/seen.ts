// FL1 board 4: one reading per verified viewer, workspace and month in this tab. When the next reading differs,
// the changed cards say "Just now", the header says "Updated" and
// "Before and now" lists each change. Nothing here is sent anywhere or decides anything; the server still says every state.
import { useEffect, useState } from 'react';

import type { Month } from './service';

type Hub = NonNullable<Month['hub']>;
type Reading = Record<string, { plain: string; full: string }>;
type Previous = Record<string, { plain: string; full?: string }>;
export type Change = { key: string; title: string; before: string; now: string };

const PREFIX = 'psl.finance.hub.';

const OWNER = PREFIX + 'owner';
export function bindReportHistory(viewer?: string, revision?: string) {
  const key = viewer && revision ? JSON.stringify([viewer, revision]) : null;
  try {
    if (!key || sessionStorage.getItem(OWNER) !== key) clearReportHistory();
    if (key) sessionStorage.setItem(OWNER, key);
  } catch { clearReportHistory(); }
}

export function clearReportHistory() {
  try {
    for (const key of Object.keys(window.sessionStorage)) {
      if (key.startsWith(PREFIX) || key.startsWith('psl:finance-reports-scope:')) window.sessionStorage.removeItem(key);
    }
  } catch { /* storage may be disabled */ }
  // Retire unscoped comparisons from older versions without reading their contents.
  try {
    for (const key of Object.keys(window.localStorage)) {
      if (key.startsWith(PREFIX)) window.localStorage.removeItem(key);
    }
  } catch { /* storage may be disabled */ }
}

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

export function compare(before: Previous, hub: Hub): Change[] {
  const now = read(hub);
  return [...hub.inputs, ...hub.reports].filter(i => before[i.key] && before[i.key].plain !== now[i.key].plain)
    .map(i => ({ key: i.key, title: i.title, before: before[i.key].plain, now: now[i.key].full }));
}

function stash(key: string): Previous | undefined {
  try {
    const last = window.sessionStorage.getItem(key);
    if (!last) return;
    const reading: unknown = JSON.parse(last);
    if (!reading || typeof reading !== 'object' || Array.isArray(reading)) return;
    if (Object.values(reading).every(row => typeof row?.plain === 'string')) {
      return reading as Previous;
    }
  } catch { return undefined; }
}

/** Keep the opening comparison stable while polling. No verified viewer or storage means no comparison. */
export function useChanges(viewer: string | undefined, scope: string, period: string, hub: Hub | undefined): Change[] {
  const key = viewer ? PREFIX + JSON.stringify([viewer, scope, period]) : null;
  const [opened] = useState(() => key ? { key, reading: stash(key) } : null);
  useEffect(() => {
    if (!key || !hub) return;
    try { window.sessionStorage.setItem(key, JSON.stringify(Object.fromEntries(
      Object.entries(read(hub)).map(([id, { plain }]) => [id, { plain }]),
    ))); } catch { /* storage unavailable: no comparison */ }
  }, [key, hub]);
  return opened && opened.key === key && opened.reading && hub ? compare(opened.reading, hub) : [];
}

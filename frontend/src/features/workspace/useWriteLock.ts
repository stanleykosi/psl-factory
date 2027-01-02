'use client';

// The locking both write hooks share (useWorkspaceStep for the v7 item, useWorkCommand for the live item):
// one write at a time, guarded synchronously by a ref so a double click sends once, a `pending` token for the
// press that is running, and a set of keys that stay locked after an outcome that may or may not have happened.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';

export function useWriteLock() {
  const [pending, setPending] = useState<string | null>(null);
  const [locked, setLocked] = useState<ReadonlySet<string>>(() => new Set());
  const writing = useRef(false);

  /** Takes the write slot; false when a write is already running (nothing may be sent). */
  const begin = useCallback((token: string) => {
    if (writing.current) return false;
    writing.current = true;
    setPending(token);
    return true;
  }, []);
  const end = useCallback(() => {
    writing.current = false;
    setPending(null);
  }, []);
  const lock = useCallback((key: string) => setLocked((current) => new Set(current).add(key)), []);

  return { pending, locked, writing, begin, end, lock };
}

// ---- The same lock, kept per scope above the components (F-87, TECH-2-1) ----
// The live item's controls and every line form can be unmounted without a new read (History and back, a failed panel
// re-read). A lock held in component state would be lost with them, and a write that may have happened could be sent
// again. Only pending writes and unresolved holds need to outlive the components.

// An uncertain keyed operation keeps its original idempotency key alongside the hold, even across remounts.
// `resend` holds the read a press was made from, for the locks a later read lifts at the same revision.
type Shared = { pending: string | null; locked: ReadonlyMap<string, string | undefined>; unread: symbol | null; resend?: ReadonlyMap<string, symbol> };
const EMPTY: Shared = { pending: null, locked: new Map(), unread: null };
const states = new Map<string, Shared>();
const listeners = new Set<() => void>();

const read = (scope: string): Shared => states.get(scope) ?? EMPTY;
function change(scope: string, patch: Partial<Shared>) {
  const next = { ...read(scope), ...patch };
  // A settled scope needs no retention. Never evict a pending write or an unresolved hold.
  if (next.pending === null && !next.locked.size && !next.unread) states.delete(scope);
  else states.set(scope, next);
  listeners.forEach((listener) => listener());
}
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

// A symbol identifies a particular GET without retaining the work item or its private readbacks.
const stamps = new WeakMap<object, symbol>();
export function readStamp(item: object) {
  let stamp = stamps.get(item);
  if (!stamp) {
    stamp = Symbol();
    stamps.set(item, stamp);
  }
  return stamp;
}

export function shareReadStamp(source: object, target: object) {
  stamps.set(target, readStamp(source));
}

export function clearUnreadLocks() {
  for (const [scope, state] of states) if (state.unread) change(scope, { unread: null });
}

/** A shared write slot and operation holds. `unread` is the item a failed re-read left unread (null: none). */
export function useScopedWriteLock(scope: string, item?: { revision: number | null }) {
  const { pending, locked, unread } = useSyncExternalStore(subscribe, () => read(scope), () => EMPTY);
  useEffect(() => {
    if (!item || pending !== null) return;
    const current = read(scope);
    if (current.pending !== null) return;
    const retained = new Map(current.locked);
    for (const key of retained.keys()) {
      const previous = /@(\d+)$/.exec(key);
      if (previous && item.revision !== null && Number.parseInt(previous[1], 10) < item.revision) retained.delete(key);
      const from = current.resend?.get(key);
      if (from && from !== readStamp(item)) retained.delete(key);
    }
    const unread = current.unread === readStamp(item) ? current.unread : null;
    if (retained.size !== current.locked.size || unread !== current.unread) change(scope, { locked: retained, unread });
  }, [item, pending, scope]);
  const begin = useCallback(
    (token: string, key = token) => {
      const current = read(scope);
      if (current.pending !== null || current.locked.has(key)) return false;
      change(scope, { pending: token });
      return true;
    },
    [scope],
  );
  const end = useCallback(() => {
    change(scope, { pending: null });
  }, [scope]);
  const lock = useCallback(
    (key: string, operation?: string, from?: object) => {
      const resend = new Map(read(scope).resend);
      if (from) resend.set(key, readStamp(from));
      else resend.delete(key);
      change(scope, { locked: new Map(read(scope).locked).set(key, operation), resend });
    },
    [scope],
  );
  const setUnread = useCallback((item: object | null) => change(scope, { unread: item ? readStamp(item) : null }), [scope]);
  return { pending, locked, unread, begin, end, lock, setUnread };
}

/** Test seam: forget every scope (a full page load does this in the browser). */
export function resetScopedWriteLocks() {
  states.clear();
  listeners.forEach((listener) => listener());
}

'use client';

// The locking both write hooks share (useWorkspaceStep for the v7 item, useWorkCommand for the live item):
// one write at a time, guarded synchronously by a ref so a double click sends once, a `pending` token for the
// press that is running, and a set of keys that stay locked after an outcome that may or may not have happened.
import { useCallback, useRef, useState, useSyncExternalStore } from 'react';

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
type Shared = { pending: string | null; locked: ReadonlyMap<string, string | undefined>; unread: object | null };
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

/** A shared write slot and operation holds. `unread` is the item a failed re-read left unread (null: none). */
export function useScopedWriteLock(scope: string) {
  const { pending, locked, unread } = useSyncExternalStore(subscribe, () => read(scope), () => EMPTY);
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
  const lock = useCallback((key: string, operation?: string) => change(scope, { locked: new Map(read(scope).locked).set(key, operation) }), [scope]);
  const setUnread = useCallback((item: object | null) => change(scope, { unread: item }), [scope]);
  return { pending, locked, unread, begin, end, lock, setUnread };
}

/** Test seam: forget every scope (a full page load does this in the browser). */
export function resetScopedWriteLocks() {
  states.clear();
  listeners.forEach((listener) => listener());
}

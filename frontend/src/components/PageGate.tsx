'use client';

// One "page ready" gate (design engineer, 6 Dec 2026): a page that fills from several reads shows one page-shaped
// skeleton until every first read has settled (arrived or failed), then draws everything together. The content is
// mounted behind the skeleton so its reads start at once; a panel holds the gate while it renders a GateSlot
// (or LoadingState) and lets go when that goes away. Once open the gate stays open: refetches never bring the
// skeleton back. After the ceiling the page opens anyway and a panel still waiting keeps its own placeholder.
import { createContext, useContext, useEffect, useId, useLayoutEffect, useState, type ReactNode } from 'react';

import { Skeleton } from './Loading';
import { cx } from './internal';

/** How long the page waits for its slowest first read before it draws what it has. */
export const GATE_CEILING_MS = 8000;

type Gate = { hold: (id: string) => void; release: (id: string) => void };
const GateContext = createContext<Gate | null>(null);

/** The page's shape while it loads: the header, the station bar and a stack of cards. Announced once, politely. */
export function PageSkeleton({ cards = 4, stations = true, className }: { cards?: number; stations?: boolean; className?: string }) {
  return (
    <div className={cx('cmp-pageskel', className)}>
      <span className="cmp-sr" role="status">
        Loading…
      </span>
      <div className="cmp-pageskel__head" aria-hidden="true">
        <span className="psl-skel cmp-pageskel__crumb" />
        <span className="psl-skel cmp-pageskel__title" />
        <span className="psl-skel cmp-pageskel__sub" />
      </div>
      {stations && (
        <div className="cmp-pageskel__stations" aria-hidden="true">
          {[0, 1, 2, 3].map((i) => (
            <span key={i} className="psl-skel" />
          ))}
        </div>
      )}
      {Array.from({ length: cards }, (_, i) => (
        <Skeleton key={i} widths={i % 2 ? [80, 55] : [45, 90, 65]} />
      ))}
    </div>
  );
}

/**
 * `hold` keeps the page on its skeleton while the page's own first read (the one that says what to draw) is still out.
 * Give the gate a `key` that changes with the page (the record or the tab) so a new page starts closed.
 */
export function PageGate({ hold = false, cards, stations, ceilingMs = GATE_CEILING_MS, className, children }: { hold?: boolean; cards?: number; stations?: boolean; ceilingMs?: number; className?: string; children: ReactNode }) {
  const [held, setHeld] = useState(0);
  const [armed, setArmed] = useState(false);
  const [late, setLate] = useState(false);
  const [open, setOpen] = useState(false);

  const [gate] = useState<Gate>(() => {
    const holders = new Set<string>();
    return {
      hold: (id) => {
        holders.add(id);
        setHeld(holders.size);
      },
      release: (id) => {
        if (holders.delete(id)) setHeld(holders.size);
      },
    };
  });

  // Children's effects have run (and their panels have held the gate) before this one arms it.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (!hold) setArmed(true);
  }, [hold]);

  useEffect(() => {
    if (!armed || open) return;
    const timer = setTimeout(() => setLate(true), ceilingMs);
    return () => clearTimeout(timer);
  }, [armed, open, ceilingMs]);

  const ready = armed && (late || held === 0);
  if (ready && !open) setOpen(true);

  const shown = open || ready;
  return (
    <GateContext.Provider value={gate}>
      <div className={cx('cmp-pagegate', className)} aria-busy={!shown || undefined}>
        {!shown && <PageSkeleton cards={cards} stations={stations} />}
        <div className="cmp-pagegate__body" hidden={!shown}>
          {children}
        </div>
      </div>
    </GateContext.Provider>
  );
}

/** Holds the page's gate while `settled` is false; settled means the read arrived or failed. Outside a gate it does nothing. */
export function useGateSlot(settled: boolean) {
  const gate = useContext(GateContext);
  const id = useId();
  // Held in a layout effect so the hold exists before the gate looks.
  useLayoutEffect(() => {
    if (!gate || settled) return;
    gate.hold(id);
    return () => gate.release(id);
  }, [gate, id, settled]);
}

/** A slot as an element, for a parent that owns the read: `<GateSlot settled={tracking !== null || error !== null} />`. */
export function GateSlot({ settled = false }: { settled?: boolean }) {
  useGateSlot(settled);
  return null;
}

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
const GateOpenContext = createContext(true);

/** The page shapes the skeleton comes in: the work item (header, station bar, cards), a plain page, a list, a tabbed page. */
export type PageShape = 'work' | 'page' | 'list' | 'tabs';

/** The shape that fits a route, so the shell (before the page mounts) and the page's own gate draw the same skeleton. */
export function shapeForPath(pathname: string | null): PageShape {
  const path = pathname ?? '';
  if (path.startsWith('/work/')) return 'work';
  if (path.startsWith('/setup') || path.startsWith('/finance/payroll')) return 'tabs';
  if (/^\/(projects|clients|my-work|exceptions|verified|notifications|assistant|finance\/payments|finance\/month-end)\/?$/.test(path)) return 'list';
  return 'page';
}

/** The page's shape while it loads: the header and what the page is made of. Announced once, politely. */
export function PageSkeleton({ shape = 'work', className }: { shape?: PageShape; className?: string }) {
  return (
    <div className={cx('cmp-pageskel', `cmp-pageskel--${shape}`, className)}>
      <span className="cmp-sr" role="status">
        Loading…
      </span>
      <div className="cmp-pageskel__head" aria-hidden="true">
        {shape !== 'list' && <span className="psl-skel cmp-pageskel__crumb" />}
        <span className="psl-skel cmp-pageskel__title" />
        <span className="psl-skel cmp-pageskel__sub" />
      </div>
      {shape === 'work' && <StationSkeleton />}
      {shape === 'tabs' && (
        <div className="cmp-pageskel__tabs" aria-hidden="true">
          {[0, 1, 2, 3].map((i) => (
            <span key={i} className="psl-skel" />
          ))}
        </div>
      )}
      {shape === 'list' && (
        <div className="cmp-pageskel__rows" aria-hidden="true">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <span key={i} className="psl-skel" />
          ))}
        </div>
      )}
      {shape !== 'list' && shape !== 'work' && Array.from({ length: shape === 'tabs' ? 1 : 3 }, (_, i) => (
        <Skeleton key={i} widths={i % 2 ? [80, 55] : [45, 90, 65]} />
      ))}
    </div>
  );
}

/** 7 Dec 2026 (STATION-f boards): a work page while it loads is the station layout's shape: a neutral bar of station blocks (no names, no
 *  current station: nothing is guessed before the read) and the two columns, the work on the left and the receipt on the right (one column
 *  on a phone). `bar` false: the columns only, under a station bar already drawn. */
export function StationSkeleton({ bar = true }: { bar?: boolean }) {
  return (
    <div className="cmp-stationskel" aria-hidden="true">
      {bar && (
        <div className="cmp-pageskel__stations">
          {Array.from({ length: 9 }, (_, i) => (
            <span key={i} className="psl-skel" />
          ))}
        </div>
      )}
      <div className="cmp-stationskel__cols">
        <div className="cmp-stationskel__work">
          <span className="psl-skel cmp-stationskel__head" />
          {[70, 90, 55, 80].map((w) => (
            <span key={w} className="psl-skel" style={{ width: `${w}%` }} />
          ))}
        </div>
        <div className="cmp-stationskel__receipt">
          <span className="cmp-stationskel__strip" />
          {[85, 60, 75].map((w) => (
            <span key={w} className="psl-skel" style={{ width: `${w}%` }} />
          ))}
        </div>
      </div>
    </div>
  );
}

/** The shape the shell found for the current route; a PageGate and a RouteSkeleton draw it unless told otherwise. */
export const PageShapeContext = createContext<PageShape>('page');

/** The skeleton for a route's Suspense fallback: the shape that fits the address. */
export function RouteSkeleton() {
  return <PageSkeleton shape={useContext(PageShapeContext)} />;
}

/**
 * `hold` keeps the page on its skeleton while the page's own first read (the one that says what to draw) is still out.
 * The skeleton's shape follows the route unless `shape` says otherwise. Give the gate a `key` that changes with the page (the record or the tab) so a new page starts closed.
 */
export function PageGate({ hold = false, shape, ceilingMs = GATE_CEILING_MS, className, children }: { hold?: boolean; shape?: PageShape; ceilingMs?: number; className?: string; children: ReactNode }) {
  const routeShape = useContext(PageShapeContext);
  const outerOpen = useContext(GateOpenContext);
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
        {!shown && <PageSkeleton shape={shape ?? routeShape} />}
        <div className="cmp-pagegate__body" hidden={!shown}>
          <GateOpenContext.Provider value={outerOpen && shown}>{children}</GateOpenContext.Provider>
        </div>
      </div>
    </GateContext.Provider>
  );
}

/** Whether the page is on screen: false while its gate still shows the skeleton. Outside a gate it is always true. */
export const useGateOpen = () => useContext(GateOpenContext);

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

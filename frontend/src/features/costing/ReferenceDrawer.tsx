'use client';

// 7 Dec 2026 (CON-SP-F): the Costing line's page is the title, the station bar and the station's two panels. What used to stack under it (the
// bid document, the rates, the discount, the approvals so far, the line's records) sits behind the receipt's REFERENCE links in a side drawer.
// The panels stay mounted (the page's station bar reads from them); a panel's sections and its forms other than the station's own are drawn
// into the drawer through a portal.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { Button } from '@/components';

export type RefKey = 'bid' | 'rates' | 'rule' | 'approvals' | 'estimate' | 'response';
const SECTION_OF: Record<RefKey, string> = { bid: 'sow', estimate: 'sow', rates: 'project-rates', rule: 'project-rates', approvals: 'commercial-decisions', response: 'commercial-response' };
const SECTIONS: { panel: string; title: string }[] = [
  { panel: 'sow', title: 'Bid document and the line’s records' },
  { panel: 'project-rates', title: 'Rates' },
  { panel: 'proposal-discount', title: 'Discount agreed with the client' },
  { panel: 'commercial-decisions', title: 'Approvals so far' },
  // 7 Dec 2026: the client's response panel was drawn as cards under every station; its records sit here, its form on the Client signs station
  { panel: 'commercial-response', title: 'The client’s response and signatures' },
];
/** The panels the drawer holds; any other panel of the line draws where it always did. */
export const DRAWER_PANELS = new Set(SECTIONS.map((x) => x.panel));
export const REF_LABELS: Record<RefKey, string> = { bid: 'Bid document', rates: 'Rates', rule: 'Costing rule', approvals: 'Approvals so far', estimate: 'Estimate', response: 'The client’s response' };

type Value = { open: (key: RefKey) => void; target: (panel: string) => HTMLElement | null; place: (panel: string, el: HTMLElement | null) => void };
const ReferenceContext = createContext<Value | null>(null);

/** The drawer's context: null outside a page that uses the drawer. */
export const useReference = () => useContext(ReferenceContext);

/** The element a panel's drawn-in content goes into; its ref callback keeps one identity so it is not called again on every render. */
function DrawerTarget({ panel, set }: { panel: string; set: (panel: string, el: HTMLElement | null) => void }) {
  const ref = useCallback((el: HTMLDivElement | null) => set(panel, el), [panel, set]);
  return <div ref={ref} />;
}

export function ReferenceProvider({ children, extra }: { children: ReactNode; extra?: ReactNode }) {
  const [open, setOpen] = useState<string | null>(null);
  const [targets, setTargets] = useState<Record<string, HTMLElement | null>>({});
  const setTarget = useCallback((panel: string, el: HTMLElement | null) => setTargets((all) => (all[panel] === el ? all : { ...all, [panel]: el })), []);
  const value = useMemo<Value>(() => ({ open: (key) => setOpen(SECTION_OF[key]), target: (panel) => targets[panel] ?? null, place: setTarget }), [targets, setTarget]);
  useEffect(() => {
    if (open) document.getElementById(`ref-${open}`)?.scrollIntoView?.({ block: 'start' });
  }, [open]);
  return (
    <ReferenceContext.Provider value={value}>
      {children}
      <aside className="sl-drawer" hidden={open === null} aria-label="Reference">
        <div className="sl-drawer__head">
          <h2 className="sl-work__title">Reference</h2>
          <Button kind="secondary" onClick={() => setOpen(null)}>
            Close
          </Button>
        </div>
        {extra}
        {SECTIONS.map((s) => (
          <section key={s.panel} id={`ref-${s.panel}`} className="sl-drawer__section" aria-label={s.title}>
            <h3 className="sl-group__head">{s.title}</h3>
            <DrawerTarget panel={s.panel} set={setTarget} />
          </section>
        ))}
      </aside>
    </ReferenceContext.Provider>
  );
}

/** "REFERENCE  Bid document  Rates  Approvals so far": the links under a receipt's button. */
export function ReferenceRow({ keys }: { keys: RefKey[] }) {
  const ref = useReference();
  if (!ref) return null;
  return (
    <p className="sl-reference">
      <span className="sl-receipt__head">Reference</span>
      {keys.map((k) => (
        <Button key={k} kind="link" onClick={() => ref.open(k)}>
          {REF_LABELS[k]}
        </Button>
      ))}
    </p>
  );
}

/** One "Reference" link (the phone's tip strip). */
export function ReferenceLink() {
  const ref = useReference();
  if (!ref) return null;
  return (
    <Button kind="link" onClick={() => ref.open('bid')}>
      Reference
    </Button>
  );
}

/** A place on a station page that another panel draws its form into (the Client signs station holds the client's response form). */
export function PanelSlot({ name }: { name: string }) {
  const ref = useReference();
  const place = ref?.place;
  const set = useCallback((el: HTMLDivElement | null) => place?.(name, el), [name, place]);
  return ref ? <div ref={set} className="sl-slot" /> : null;
}

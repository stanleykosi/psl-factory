'use client';

// 10 Dec 2026: the "REFERENCE" links under a station's receipt and the side drawer they open, for the stations of the PM lines (the signed
// SOW, the bid document, the records so far). Each link opens its own section of the drawer.
import { useState, type ReactNode } from 'react';

import { Button } from '@/components';

import './stations.css';

export type ReferenceItem = { key: string; label: string; body: ReactNode };

/** `links` goes in the receipt's `reference` slot; `drawer` is drawn once, anywhere on the page. */
export function useReference(items: ReferenceItem[]): { links: ReactNode; drawer: ReactNode } {
  const [open, setOpen] = useState<string | null>(null);
  const links =
    items.length === 0 ? null : (
      <p className="sl-reference">
        <span className="sl-receipt__head">Reference</span>
        {items.map((i) => (
          <Button key={i.key} kind="link" onClick={() => setOpen(i.key)}>
            {i.label}
          </Button>
        ))}
      </p>
    );
  const drawer = (
    <aside className="sl-drawer" hidden={open === null} aria-label="Reference">
      <div className="sl-drawer__head">
        <h2 className="sl-work__title">Reference</h2>
        <Button kind="secondary" onClick={() => setOpen(null)}>
          Close
        </Button>
      </div>
      {items
        .filter((i) => open === null || i.key === open)
        .map((i) => (
          <section key={i.key} className="sl-drawer__section" aria-label={i.label}>
            <h3 className="sl-group__head">{i.label}</h3>
            {i.body}
          </section>
        ))}
    </aside>
  );
  return { links, drawer };
}

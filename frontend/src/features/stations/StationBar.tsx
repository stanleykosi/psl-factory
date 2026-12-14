'use client';
/* eslint-disable no-restricted-syntax -- each station is the board's own tap target (a coloured segment and a list row), drawn by .st-phonebar */

// 10 Dec 2026: the station bar of the PM lines. Desktop: the Costing line's numbered blocks (Done / Your turn / Waiting / Not yet), each
// one clickable so anyone who may see the work can step back through what was done. Phone: the board's compact bar, one tap target per
// station, and "n of N · name · state" opening the list. Nothing here decides who may act.
import { useState } from 'react';

import { useIsPhone } from '@/components';
import type { LinePage } from '@/features/work-item/live/LineStations';
import { blocksOf, StationBlocks } from '@/features/work-item/live/StationBlocks';

import './stations.css';

export function StationBar({ page, label, viewing, onSelect, texts }: { page: LinePage; label: string; viewing: string | null; onSelect: (key: string) => void; /** A station's own words, by key (the invoice line's "Sent 15 Apr"). */ texts?: Partial<Record<string, string | null>> }) {
  const phone = useIsPhone();
  const [open, setOpen] = useState(false);
  if (!phone) return <StationBlocks page={page} label={label} viewing={viewing} onSelect={onSelect} texts={texts} />;
  const blocks = blocksOf(page, undefined, texts);
  const finished = page.current === null;
  const at = Math.max(0, blocks.findIndex((b) => b.key === (viewing ?? page.current)));
  const here = blocks[at];
  const pick = (key: string) => {
    onSelect(key);
    setOpen(false);
  };
  return (
    <section className="st-phonebar" aria-label="Stations">
      <div className="st-phonebar__segs" role="group" aria-label={finished ? `${label}, all ${blocks.length} done` : `${label}, ${at + 1} of ${blocks.length}: ${here.label}`}>
        {blocks.map((b, i) => (
          <button key={b.key} type="button" className="st-phonebar__seg" data-kind={b.kind} aria-pressed={b.key === here.key} aria-current={page.current === b.key ? 'step' : undefined} aria-label={`Station ${String(i + 1).padStart(2, '0')}, ${b.label}, ${b.text}`} onClick={() => pick(b.key)}>
            <i />
          </button>
        ))}
      </div>
      <details className="st-phonebar__list" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          <span>
            <strong>
              {at + 1} of {blocks.length}
            </strong>{' '}
            · {here.label} · <em>{here.text}</em>
          </span>
        </summary>
        {blocks.map((b, i) => (
          <button key={b.key} type="button" className="st-phonebar__item" aria-current={b.key === here.key ? 'step' : undefined} onClick={() => pick(b.key)}>
            <b>{String(i + 1).padStart(2, '0')}</b>
            <span>{b.label}</span>
            <small>{b.text}</small>
          </button>
        ))}
      </details>
    </section>
  );
}

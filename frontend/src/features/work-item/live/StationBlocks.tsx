'use client';
/* eslint-disable no-restricted-syntax -- each block is the board's own button, drawn by .sl-block__btn */

// 7 Dec 2026 (CON-SP-F, "Live receipt"): the block station bar across a line's stations. Done blocks are dark, with a white divider
// between two neighbouring dark blocks and a dark one otherwise; the current station is orange "Your turn" when it is the viewer's
// turn, else pale blue "Waiting" or "Working" (an agent); the rest read "Not yet". A phone draws the one-line bar. Clicking a block
// asks to look at that station's page (the current one by default). Nothing here decides who may act.
import { MiniStationBar, useIsPhone, type StationStatus } from '@/components';

import type { LinePage } from './LineStations';

import './station-layout.css';

export const DARK = 'var(--ink)';
export const WHITE = 'var(--on-strong)';

type Kind = 'done' | 'you' | 'waiting' | 'stopped' | 'todo';
type Block = { key: string; label: string; kind: Kind; text: string };

/** `current`: 7 Dec 2026, the Costing boards draw the current block orange in every state (the reader's turn, someone else's, the automatic
 *  Costing) with the board's words; other lines keep the pale blue Waiting/Working block. */
export function blocksOf(page: LinePage, current?: { text: string }, texts?: Partial<Record<string, string | null>>): Block[] {
  return page.stations.map((s): Block => {
    // 14 Dec 2026 (F01 invoice boards): a line may give a station's own words ("Sent 15 Apr", "Overdue · 3 days") for a done or current block
    const own = texts?.[s.key] ?? null;
    if (s.status === 'done') return { key: s.key, label: s.label, kind: 'done', text: own ?? 'Done' };
    if (s.status === 'skipped') return { key: s.key, label: s.label, kind: 'todo', text: 'Skipped' };
    if (s.status === 'todo') return { key: s.key, label: s.label, kind: 'todo', text: 'Not yet' };
    if (page.closed) return { key: s.key, label: s.label, kind: 'stopped', text: 'Closed' };
    if (page.next.for_you) return { key: s.key, label: s.label, kind: 'you', text: own ?? 'Your turn' };
    if (current) return { key: s.key, label: s.label, kind: 'you', text: current.text };
    return { key: s.key, label: s.label, kind: 'waiting', text: own ?? (s.agent ? 'Working' : 'Waiting') };
  });
}

const MINI: Record<Kind, StationStatus> = { done: 'done', you: 'person', waiting: 'waiting', stopped: 'stopped', todo: 'todo' };

export function StationBlocks({ page, label = 'Stations', viewing, onSelect, current, texts }: { page: LinePage; label?: string; /** The station key being looked at (the current one by default). */ viewing?: string | null; onSelect?: (key: string) => void; /** The current block's words when it is not the reader's turn (drawn orange, as the Costing boards do). */ current?: { text: string }; /** A station's own words, by key, from the line's read. */ texts?: Partial<Record<string, string | null>> }) {
  const phone = useIsPhone();
  const blocks = blocksOf(page, current, texts);
  const at = Math.max(0, blocks.findIndex((b) => b.kind !== 'done' && b.kind !== 'todo'));
  const finished = page.current === null;
  if (phone) {
    return (
      <section className="work-psltrack work-psltrack--mini" aria-label="Stations">
        <MiniStationBar stations={blocks.map((b) => MINI[b.kind])} text={finished ? `All ${blocks.length} stations done` : `${at + 1} of ${blocks.length} · ${blocks[at].label}`} />
      </section>
    );
  }
  return (
    <section aria-label="Stations">
      <ol className="sl-blocks" aria-label={finished ? `${label}, all ${blocks.length} done` : `${label}, ${at + 1} of ${blocks.length}: ${blocks[at].label}`}>
        {blocks.map((b, i) => {
          const joined = i > 0 && b.kind === 'done' && blocks[i - 1].kind === 'done';
          return (
            <li
              key={b.key}
              className={`sl-block sl-block--${b.kind}`}
              data-viewing={viewing === b.key && b.key !== page.current ? 'true' : undefined}
              style={i > 0 ? { borderLeft: `2px solid ${joined ? WHITE : DARK}` } : undefined}
            >
              <button type="button" className="sl-block__btn" aria-current={page.current === b.key ? 'step' : undefined} aria-pressed={onSelect ? viewing === b.key : undefined} onClick={() => onSelect?.(b.key)}>
                <b>{String(i + 1).padStart(2, '0')}</b>
                <strong>{b.label}</strong>
                <span>{b.text}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

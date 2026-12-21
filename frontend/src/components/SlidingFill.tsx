'use client';

// The selected fill of Tabs and Segmented slides from the old option to the new one (styles/motion.css), fast at
// first and settling on arrival. How: a copy of the row, drawn as if every option were selected (ink, white text),
// sits over the real one and is clipped to the selected option; choosing another moves the clip. The colours are
// always already right as the fill passes, so there is no colour change to time. The copy is decoration only:
// hidden from assistive technology, never focused or clicked, and its words are drawn from attributes so the page
// text is not doubled. It is drawn only in a browser that can measure the row (not on the server or in tests);
// until then the real row shows the selection as before.
import { useLayoutEffect, useRef, useSyncExternalStore, type RefObject } from 'react';

import { cx } from './internal';

export type SlideItem = { label: string; count?: number; atLeast?: boolean; className: string };

const noSubscribe = () => () => {};

/** Places the copy over the selected option, again whenever the row changes size (a count arrives, the window narrows). */
export function useSlidingFill(list: RefObject<HTMLElement | null>, items: RefObject<(HTMLElement | null)[]>, at: number) {
  const copy = useRef<HTMLDivElement>(null);
  const ready = useSyncExternalStore(noSubscribe, () => typeof ResizeObserver === 'function', () => false);

  useLayoutEffect(() => {
    const box = list.current;
    const layer = copy.current;
    if (!ready || !box || !layer) return undefined;
    const place = () => {
      const all = items.current.filter((el): el is HTMLElement => el !== null);
      // Multi-row wrapped tab bars cannot use a single-row horizontal clip overlay without bleeding across rows.
      const isWrapped = all.length > 1 && all.some((el) => el.offsetTop !== all[0].offsetTop);
      box.classList.toggle('is-sliding', !isWrapped);
      layer.style.display = isWrapped ? 'none' : '';
      if (isWrapped) return;
      const width = Math.max(0, ...all.map((el) => el.offsetLeft + el.offsetWidth));
      layer.style.width = `${width}px`;
      const el = at >= 0 ? items.current[at] : null;
      layer.style.clipPath = el ? `inset(0 ${width - el.offsetLeft - el.offsetWidth}px 0 ${el.offsetLeft}px)` : 'inset(0 100% 0 0)';
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(box);
    return () => watch.disconnect();
  }, [ready, at, list, items]);

  return { ready, copy };
}

export function SlideCopy({ copy, items, selected }: { copy: RefObject<HTMLDivElement | null>; items: SlideItem[]; selected: number }) {
  return (
    <div ref={copy} className="cmp-slide" aria-hidden="true" inert>
      {items.map((item, i) => (
        <span key={i} className={cx(item.className, i === selected && 'is-on')}>
          <span data-text={item.label} />
          {item.count !== undefined && <span className="psl-badge" data-text={item.atLeast ? `${item.count}+` : String(item.count)} />}
        </span>
      ))}
    </div>
  );
}

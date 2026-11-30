'use client';

// "Sources": the records the person lets the agent read for this question (`available_sources`, up to 5). The list shows
// labels only; the key is what is sent. Choosing a source is the person's own pointer; the server re-checks it.
import { useId, useRef, useState } from 'react';

import { Button, Checkbox, useIsPhone, useKeepInView } from '@/components';

import { MAX_SOURCES } from './labels';
import type { Source } from './types';

export function SourcePicker({ available, selected, onToggle }: { available: Source[]; selected: string[]; onToggle: (key: string) => void }) {
  const phone = useIsPhone();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useKeepInView(pop, open);
  const popId = useId();
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  return (
    <span className="cmp-anchor as-mention">
      <Button
        ref={button}
        kind="bare"
        className="as-tool"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        disabled={available.length === 0}
        onClick={() => (open ? close() : setOpen(true))}
      >
        {selected.length > 0 ? `Sources (${selected.length})` : phone ? 'Sources' : 'Choose sources'}
      </Button>
      {open && (
        // Esc closes and returns focus to the button.
        // eslint-disable-next-line jsx-a11y/no-static-element-interactions
        <div ref={pop} id={popId} className="psl-pop cmp-pop cmp-pop--up as-mention__pop" onKeyDown={(event) => event.key === 'Escape' && (event.stopPropagation(), close())}>
          <p className="psl-hint as-mention__note">Up to {MAX_SOURCES} records the agent may read for this question.</p>
          <ul className="as-mention__list">
            {available.map((source) => (
              <li key={source.key}>
                <Checkbox label={source.label} checked={selected.includes(source.key)} onChange={() => onToggle(source.key)} />
              </li>
            ))}
          </ul>
          <Button kind="secondary" size="sm" onClick={close}>
            Done
          </Button>
        </div>
      )}
    </span>
  );
}

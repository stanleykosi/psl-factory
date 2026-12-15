'use client';

// Do not build every project’s evidence list just to read a conversation. Request
// the current list when someone wants to pin a source, then submit only its key.
import { useEffect, useId, useRef, useState } from 'react';

import { Button, Checkbox, SearchField, useIsPhone, useKeepInView } from '@/components';

import { MAX_SOURCES } from './labels';
import type { Conversation, Source } from './types';

export function SourcePicker({ available, selected, onToggle, onLoad }: {
  available: Source[];
  selected: string[];
  onToggle: (key: string) => void;
  onLoad: () => Promise<Conversation | undefined>;
}) {
  const phone = useIsPhone();
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<'idle' | 'loading' | 'failed'>('idle');
  const [search, setSearch] = useState('');
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useKeepInView(pop, open);
  const popId = useId();
  function close() {
    setOpen(false);
    button.current?.focus();
  }
  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      const node = event.target as Node;
      if (!button.current?.contains(node) && !pop.current?.contains(node)) setOpen(false);
    }
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);
  async function load() {
    if (status === 'loading') return;
    setStatus('loading');
    const current = await onLoad();
    setStatus(current ? 'idle' : 'failed');
  }
  function toggle() {
    if (open) return close();
    setSearch('');
    setOpen(true);
    if (!available.length) void load();
  }
  const term = search.trim().toLocaleLowerCase();
  const matches = open && term ? available.filter((source) => source.label.toLocaleLowerCase().includes(term)) : available;
  return (
    <div className="cmp-anchor as-mention">
      <Button
        ref={button}
        kind="bare"
        className="as-tool"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        onClick={toggle}
        onKeyDown={(event) => { if (event.key === 'Escape' && open) close(); }}
      >
        {selected.length > 0 ? 'Sources (' + selected.length + ')' : phone ? 'Sources' : 'Choose sources'}
      </Button>
      {open && (
        // eslint-disable-next-line jsx-a11y/no-static-element-interactions
        <div ref={pop} id={popId} className="psl-pop cmp-pop cmp-pop--up as-mention__pop" onKeyDown={(event) => event.key === 'Escape' && (event.stopPropagation(), close())}>
          <p className="psl-hint as-mention__note">Focus the answer on up to {MAX_SOURCES} records.</p>
          {status === 'loading' && <p role="status">Checking your sources…</p>}
          {status === 'failed' && <Button kind="secondary" size="sm" onClick={() => void load()}>Try loading sources again</Button>}
          {available.length > 7 && <SearchField label="Find a source" value={search} onChange={setSearch} placeholder="Find a source" onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault(); }} />}
          {status === 'idle' && !matches.length && <p className="psl-hint">{available.length ? 'No matches.' : 'No sources to choose from yet.'}</p>}
          <ul className="as-mention__list">
            {matches.map((source) => (
              <li key={source.key}>
                <Checkbox label={source.label} checked={selected.includes(source.key)} onChange={() => onToggle(source.key)} />
              </li>
            ))}
          </ul>
          <Button kind="secondary" size="sm" onClick={close}>Done</Button>
        </div>
      )}
    </div>
  );
}

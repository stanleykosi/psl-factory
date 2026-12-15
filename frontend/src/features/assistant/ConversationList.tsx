'use client';

import NextLink from 'next/link';
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react';

import { AGENTS, AgentAvatar, BottomSheet, Button, ErrorState, IconButton, Menu, SearchField, Segmented, Skeleton, Tag, TextField, useIsPhone, useMenuButton, type MenuItem, type TagTone } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { badgeWords, NO_CONVERSATIONS, NO_QUESTIONS, SCOPE_WORDS, watWords } from './labels';
import { badgeState, type BadgeState } from './model';
import type { ConversationRow, HistoryChange } from './types';
import type { HistoryControls, ListState } from './useConversationList';

// Search only the loaded, authorised rows. A name with or without diacritics matches.
const fold = (value: string) => value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
const title = (row: ConversationRow) => row.custom_title || row.topic || row.title;
const BADGE_TONE: Record<BadgeState, TagTone> = { working: 'agent', answered: 'neutral', cant: 'neutral' };
const SAVED = {
  pin: 'Pinned to the top of Recent.',
  unpin: 'Pin removed.',
  rename: 'Conversation renamed.',
  archive: 'Moved to Archived. Messages and work are unchanged.',
  restore: 'Moved back to Recent.',
};

type Action = HistoryChange['action'];

function Options({ row, busy, choose }: {
  row: ConversationRow; busy: boolean; choose: (action: Action) => void;
}) {
  const menu = useMenuButton();
  const name = 'Options for ' + title(row) + ' · ' + AGENTS[row.agent].name + ' · ' + watWords(row.updated_at);
  const items: MenuItem[] = [];
  const add = (key: Action, label: string) => items.push({ key, label, onSelect: () => choose(key) });
  if (row.can_rename) add('rename', 'Rename');
  if (row.archived) add('restore', 'Restore');
  else {
    if (row.pinned) add('unpin', 'Unpin');
    else add('pin', 'Pin');
    add('archive', 'Archive');
  }
  return (
    <div className="as-entry__menu">
      <IconButton {...menu.triggerProps} label={name} bare icon="more" disabled={busy} />
      {menu.open && !busy && <Menu id={menu.id} label={name} items={items} initial={menu.open}
        onClose={menu.close} triggerRef={menu.triggerRef} align="end" />}
    </div>
  );
}

function Row({ row, current, onOpen }: { row: ConversationRow; current: boolean; onOpen?: () => void }) {
  const badge = badgeState(row.last_status);
  return (
    <NextLink prefetch={false} href={'/assistant/' + encodeURIComponent(row.conversation_id)} className="as-row"
      aria-current={current ? 'page' : undefined} onClick={onOpen}>
      <span className="as-row__heading">
        <AgentAvatar agent={row.agent} />
        <span className="as-row__title" title={title(row)}>{title(row)}</span>
      </span>
      <span className="as-row__sub">
        {AGENTS[row.agent].name} · {SCOPE_WORDS[row.scope]} · <span className="as-row__time">Updated {watWords(row.updated_at)}</span>
      </span>
      <span className="as-row__sub as-row__status">
        {row.pinned && !row.archived && <strong>Pinned</strong>}
        {badge ? <Tag tone={BADGE_TONE[badge]} pulse={badge === 'working'}>{badgeWords(badge)}</Tag>
          : row.last_status === null && NO_QUESTIONS}
      </span>
    </NextLink>
  );
}

function Rename({ row, busy, error, close, save }: {
  row: ConversationRow; busy: boolean; error?: string; close: () => void; save: (name: string) => void;
}) {
  const phone = useIsPhone();
  const field = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(title(row));
  const clean = name.trim().replace(/\s+/g, ' ');
  const length = [...clean].length;
  const tooLong = length > 88;
  useEffect(() => {
    field.current?.select();
  }, []);
  return (
    <BottomSheet title="Rename conversation" className="as-rename" grab={phone} initialFocus={field} onClose={close}>
      <form className="as-rename__form" onSubmit={(event) => {
        event.preventDefault();
        if (!busy && !tooLong) save(clean);
      }}>
        <TextField ref={field} phone={phone} label="Conversation name" value={name}
          autoComplete="off" readOnly={busy} onChange={(event) => setName(event.currentTarget.value)}
          hint="Only you see this name. Leave it blank to use the original title."
          error={tooLong ? 'Use up to 88 characters. You’ve entered ' + length + '.' : undefined} />
        {error && <p className="psl-error" role="alert">{error}</p>}
        <div className="as-rename__actions">
          <Button kind="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" busy={busy} busyLabel="Saving…" disabled={tooLong}>Save name</Button>
        </div>
      </form>
    </BottomSheet>
  );
}

type Notice = { error: boolean; message: string };

export function ConversationList({ state, history, currentId, initialFocus, onRetry, pathname, onOpen, onNew }: {
  state: ListState;
  history?: HistoryControls;
  initialFocus?: Ref<HTMLButtonElement | null>;
  currentId?: string;
  onRetry: () => void;
  pathname: string;
  onOpen?: () => void;
  onNew?: () => void;
}) {
  const phone = useIsPhone();
  const root = useRef<HTMLDivElement>(null);
  const focus = useRef<string | undefined>(undefined);
  const older = useRef<Set<string> | undefined>(undefined);
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<string>();
  const [notice, setNotice] = useState<Notice>();
  const archived = !!history?.archived;
  // The phone sheet would otherwise open the search field and soft keyboard.
  useImperativeHandle<HTMLButtonElement | null, HTMLButtonElement | null>(
    initialFocus, () => root.current?.querySelector<HTMLButtonElement>('[role="radio"][aria-checked="true"]') ?? null);
  const items = state.status === 'ready' ? state.items : [];
  const edited = items.find((row) => row.conversation_id === editing && row.can_rename);
  const terms = fold(search).split(/\s+/).filter(Boolean);
  const rows = terms.length ? items.filter((row) => {
    const who = AGENTS[row.agent];
    const text = fold([row.title, row.custom_title, row.topic, who.name, who.team].join(' '));
    return terms.every((term) => text.includes(term));
  }) : items;

  useEffect(() => {
    if (!notice || notice.error) return;
    const timer = setTimeout(() => setNotice(undefined), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  useLayoutEffect(() => {
    const container = root.current;
    if (!container || state.status !== 'ready' || state.loadingMore || history?.pending) return;
    const id = focus.current;
    const before = older.current;
    if (!id && !before) return;
    focus.current = undefined;
    older.current = undefined;
    // Keep keyboard users at their row after a reorder. If it moved out of
    // this view, return to its selector. Never pull focus back from the chat.
    const active = document.activeElement;
    if (active && active !== document.body && !active.matches('.as-list__more, .as-entry__menu button')) return;
    const entries = Array.from(container.querySelectorAll<HTMLElement>('.as-entry'));
    const radio = container.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]');
    if (before) {
      const added = entries.find((entry) => !before.has(entry.dataset.conversation!));
      (added?.querySelector<HTMLElement>('a') ?? container.querySelector<HTMLElement>('.as-list__more') ?? radio)?.focus();
    } else {
      const entry = entries.find((item) => item.dataset.conversation === id);
      (entry?.querySelector<HTMLElement>('button') ?? radio)?.focus();
    }
  }, [state, history?.pending, notice]);

  async function change(row: ConversationRow, body: HistoryChange) {
    if (!history || history.pending) return;
    setNotice(undefined);
    const problem = await history.organize(row, body);
    focus.current = row.conversation_id;
    if (problem) setNotice({ error: true, message: problem });
    else {
      setEditing(undefined);
      setNotice({ error: false, message: body.action === 'rename' && !body.name ? 'Original title restored.' : SAVED[body.action] });
    }
  }

  function choose(row: ConversationRow, action: Action) {
    if (action === 'rename') {
      setNotice(undefined);
      setEditing(row.conversation_id);
    } else void change(row, { action });
  }

  if (state.status === 'signed_out') return <SignedOutState pathname={pathname} />;
  return (
    <div className="as-history" ref={root}>
      <div className="as-history__head">
        {history ? (
          <Segmented<'recent' | 'archived'> label="Conversation history" phone={phone} value={archived ? 'archived' : 'recent'}
            options={[{ value: 'recent', label: 'Recent' }, { value: 'archived', label: 'Archived' }]}
            onChange={(value) => {
              if (archived === (value === 'archived')) return;
              setSearch('');
              setNotice(undefined);
              older.current = undefined;
              history.select(value === 'archived');
            }} />
        ) : <h2 className="as-list__day">Recent conversations</h2>}
        {state.status === 'ready' && (items.length > 1 || state.nextBefore || search) && (
          <SearchField label="Find a conversation" placeholder="Title or agent" value={search}
            onChange={setSearch} fieldClassName="as-list__find" />
        )}
        {notice && !edited && <p className={notice.error ? 'psl-error' : 'psl-hint'} role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
        {state.status === 'ready' && state.problem === 'refresh' && (
          <p className="psl-error" role="alert">Couldn’t update your history. <Button kind="link" onClick={onRetry}>Try again</Button></p>
        )}
      </div>
      {state.status === 'loading' ? <Skeleton widths={[90, 70, 80]} /> : state.status === 'error' ? (
        <ErrorState title="Couldn’t load your conversations" onRetry={onRetry} retryLabel="Try again">
          Check your connection or try again in a moment.
        </ErrorState>
      ) : items.length === 0 && !state.nextBefore ? (
        <div className="as-list__empty">
          <strong>{archived ? 'No archived conversations.' : NO_CONVERSATIONS}</strong>
          <p>{archived ? 'Archive a conversation to keep it here. All its messages and work stay intact.'
            : 'After your first question, come back here to pick up where you left off.'}</p>
          {onNew && !archived && <Button kind="secondary" onClick={onNew}>New conversation</Button>}
        </div>
      ) : (
        <>
          <section className="as-list__group" aria-label={archived ? 'Archived conversations' : 'Conversations'}>
            {rows.map((row) => (
              <div className="as-entry" data-conversation={row.conversation_id} key={row.conversation_id}
                aria-busy={row.conversation_id === history?.pending || undefined}>
                <Row row={row} current={row.conversation_id === currentId} onOpen={onOpen} />
                {history && <Options row={row} busy={!!history.pending} choose={(action) => choose(row, action)} />}
              </div>
            ))}
          </section>
          <p className="as-list__coverage" role="status">
            {terms.length > 0 && <span className="as-list__matches">{rows.length === 0 ? 'No matching conversations.' : rows.length + (rows.length === 1 ? ' match' : ' matches')}</span>}
            As of {watWords(state.asOf)} · {items.length} {items.length === 1 ? 'conversation' : 'conversations'} loaded
          </p>
          {state.problem === 'more' && <p className="psl-error" role="alert">Couldn’t load more conversations.</p>}
          {state.nextBefore && history && (
            <Button kind="secondary" className="as-list__more" busy={state.loadingMore} busyLabel="Loading…"
              onClick={() => {
                older.current = new Set(items.map((row) => row.conversation_id));
                history.more();
              }}>{state.problem === 'more' ? 'Try again' : 'Load more'}</Button>
          )}
        </>
      )}
      {edited && <Rename row={edited} busy={!!history?.pending} error={notice?.error ? notice.message : undefined}
        close={() => { setEditing(undefined); setNotice(undefined); }}
        save={(name) => void change(edited, { action: 'rename', name })} />}
    </div>
  );
}

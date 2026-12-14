'use client';

// The person's conversations, newest first, as the server gave them (at most 25, no total). Rows are links; the open one
// is marked. Used in the left column and, on phones, in the "earlier" sheet.
import NextLink from 'next/link';
import { useState } from 'react';

import { AGENTS, AgentAvatar, Button, ErrorState, SearchField, Skeleton, Tag, type TagTone } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { badgeWords, NO_CONVERSATIONS, NO_QUESTIONS, SCOPE_WORDS, watWords } from './labels';
import { badgeState, type BadgeState } from './model';
import type { ConversationRow } from './types';
import type { ListState } from './useConversationList';

// Search only the loaded, authorised rows. A name with or without diacritics matches.
const fold = (value: string) => value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

const BADGE_TONE: Record<BadgeState, TagTone> = { working: 'agent', answered: 'neutral', cant: 'neutral' };

function Row({ row, current, onOpen }: { row: ConversationRow; current: boolean; onOpen?: () => void }) {
  const badge = badgeState(row.last_status);
  return (
    <NextLink prefetch={false} href={`/assistant/${encodeURIComponent(row.conversation_id)}`} className="as-row" aria-current={current ? 'page' : undefined} onClick={onOpen}>
      <AgentAvatar agent={row.agent} />
      <span className="as-row__text">
        <span className="as-row__title" title={row.topic || row.title}>{row.topic || row.title}</span>
        <span className="as-row__sub">
          {AGENTS[row.agent].name} · {SCOPE_WORDS[row.scope]} · <span className="as-row__time">Updated {watWords(row.updated_at)}</span>
        </span>
        <span className="as-row__sub">
          {badge ? (
            <Tag tone={BADGE_TONE[badge]} pulse={badge === 'working'}>
              {badgeWords(badge)}
            </Tag>
          ) : (
            row.last_status === null && NO_QUESTIONS
          )}
        </span>
      </span>
    </NextLink>
  );
}

export function ConversationList({ state, currentId, onRetry, pathname, onOpen, onNew }: {
  state: ListState;
  currentId?: string;
  onRetry: () => void;
  pathname: string;
  onOpen?: () => void;
  onNew?: () => void;
}) {
  const [search, setSearch] = useState('');
  if (state.status === 'loading') return <Skeleton widths={[90, 70, 80]} />;
  if (state.status === 'signed_out') return <SignedOutState pathname={pathname} />;
  if (state.status === 'error') {
    return (
      <ErrorState title="Couldn’t load your conversations" onRetry={onRetry} retryLabel="Try again">
        Nothing was changed.
      </ErrorState>
    );
  }
  if (state.items.length === 0) {
    return (
      <div className="as-list__empty">
        <strong>{NO_CONVERSATIONS}</strong>
        <p>After your first question, come back here to pick up where you left off.</p>
        {onNew && <Button kind="secondary" onClick={onNew}>New conversation</Button>}
      </div>
    );
  }
  const terms = fold(search).split(/\s+/).filter(Boolean);
  const rows = terms.length ? state.items.filter((row) => {
    const who = AGENTS[row.agent];
    const text = fold([row.title, row.topic, who.name, who.team].join(' '));
    return terms.every((term) => text.includes(term));
  }) : state.items;
  return (
    <>
      <h2 className="as-list__day">Recent conversations</h2>
      {(state.items.length > 1 || search) && (
        <SearchField label="Find a conversation" placeholder="Title or agent" value={search} onChange={setSearch} fieldClassName="as-list__find" />
      )}
      <section className="as-list__group" aria-label="Conversations">
        {rows.map((row) => (
          <Row key={row.conversation_id} row={row} current={row.conversation_id === currentId} onOpen={onOpen} />
        ))}
      </section>
      <p className="as-list__coverage" role="status">
        {terms.length > 0 && <span className="as-list__matches">{rows.length === 0 ? 'No matching conversations.' : rows.length + (rows.length === 1 ? ' match' : ' matches')}</span>}
        As of {watWords(state.asOf)} · {state.items.length} {state.items.length === 1 ? 'conversation' : 'conversations'} loaded
      </p>
    </>
  );
}

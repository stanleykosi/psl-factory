'use client';

// The person's conversations, newest first, as the server gave them (at most 25, no total). Rows are links; the open one
// is marked. Used in the left column and, on phones, in the "earlier" sheet.
import NextLink from 'next/link';

import { AgentAvatar, Button, EmptyState, ErrorState, Skeleton, Tag, type TagTone } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { badgeWords, NO_CONVERSATIONS, NO_QUESTIONS, SCOPE_WORDS, watWords } from './labels';
import { badgeState, type BadgeState } from './model';
import type { ConversationRow } from './types';
import type { ListState } from './useConversationList';

const BADGE_TONE: Record<BadgeState, TagTone> = { working: 'agent', answered: 'done', cant: 'neutral' };

function Row({ row, current, onOpen }: { row: ConversationRow; current: boolean; onOpen?: () => void }) {
  const badge = badgeState(row.last_status);
  return (
    <NextLink href={`/assistant/${encodeURIComponent(row.conversation_id)}`} className="as-row" aria-current={current ? 'page' : undefined} onClick={onOpen}>
      <AgentAvatar agent={row.agent} />
      <span className="as-row__text">
        <span className="as-row__title">{row.title}</span>
        <span className="as-row__sub">
          {SCOPE_WORDS[row.scope]} · Updated {watWords(row.updated_at)}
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
  onNew: () => void;
}) {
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
      <EmptyState
        title={NO_CONVERSATIONS}
        action={
          <Button kind="secondary" onClick={onNew}>
            New conversation
          </Button>
        }
      >
        Choose an agent and ask about any of your projects.
      </EmptyState>
    );
  }
  return (
    <>
      <section className="as-list__group" aria-label="Conversations">
        {state.items.map((row) => (
          <Row key={row.conversation_id} row={row} current={row.conversation_id === currentId} onOpen={onOpen} />
        ))}
      </section>
      <p className="as-list__coverage" role="status">
        As of {watWords(state.asOf)} · {state.items.length} {state.items.length === 1 ? 'conversation' : 'conversations'} loaded
      </p>
    </>
  );
}

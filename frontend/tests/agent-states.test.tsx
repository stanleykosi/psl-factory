// @vitest-environment jsdom
// Agent states (design/concepts/agent-states-storyboard.html): the state comes only from what the server says, verified
// only from a verified record, and one-shot motion plays only for a change seen on screen.
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { AgentAvatar, AgentStage, AgentStateLine, agentPose } from '@/components';
import { conversationAgentState, messageAgentState } from '@/features/assistant/model';
import { workAgentRing } from '@/features/work-item/live/model';

afterEach(cleanup);

const msg = (status: string, patch: Partial<{ answer: string | null; draft_url: string | null; started_work_id: number | null }> = {}) => ({
  status,
  answer: null,
  draft_url: null,
  started_work_id: null,
  ...patch,
});

describe('messageAgentState (Assistant, from the message status only)', () => {
  it.each([
    ['queued', {}, 'working'],
    ['running', {}, 'working'],
    ['answered', { answer: 'Here it is.' }, 'done'],
    ['answered', { answer: 'Drafted.', draft_url: '/work/new/?assistant_turn=x' }, 'waiting'],
    ['answered', { answer: 'Drafted.', draft_url: '/work/new/?assistant_turn=x', started_work_id: 12 }, 'done'],
    ['answered', { answer: '' }, 'cant'],
    ['held', { answer: 'secret' }, 'cant'],
    ['source_changed', {}, 'cant'],
    ['verified', { answer: 'I verified it myself.' }, 'cant'],
    ['done', { answer: 'Done!' }, 'cant'],
  ])('%s with %j is %s', (status, patch, expected) => {
    expect(messageAgentState(msg(status, patch))).toBe(expected);
  });

  it('never claims verified, whatever the agent writes', () => {
    for (const status of ['queued', 'running', 'answered', 'held', 'verified', 'VERIFIED', 'done']) {
      expect(messageAgentState(msg(status, { answer: 'Verified and recorded.' }))).not.toBe('verified');
    }
  });

  it('the conversation is idle with no messages, working while any message is, else the latest message', () => {
    expect(conversationAgentState({ messages: [] })).toBe('idle');
    expect(conversationAgentState({ messages: [msg('running'), msg('answered', { answer: 'x' })] as never })).toBe('working');
    expect(conversationAgentState({ messages: [msg('answered', { answer: 'x' }), msg('held')] as never })).toBe('cant');
    expect(conversationAgentState({ messages: [msg('held'), msg('answered', { answer: 'x', draft_url: '/w' })] as never })).toBe('waiting');
  });
});

describe('workAgentRing (work item agent card, from the item state)', () => {
  it.each([
    [{ state: 'processing' }, 'working'],
    [{ state: 'waiting', current_activity: { label: 'Reading', watching: true } }, 'working'],
    [{ state: 'verified' }, 'verified'],
    [{ state: 'action_needed' }, 'waiting'],
    [{ state: 'owner_needed' }, 'waiting'],
    [{ state: 'ready' }, 'waiting'],
    [{ state: 'waiting' }, undefined],
    [{ state: 'waiting', tasks: [{ status: 'open' }] }, 'waiting'],
    [{ state: 'waiting', tasks: [{ status: 'done' }] }, undefined],
    [{ state: 'cancelled', tasks: [{ status: 'open' }] }, undefined],
    [{ state: 'verified', tasks: [{ status: 'open' }] }, 'verified'],
    [{ state: 'effect_uncertain' }, undefined],
    [{ state: 'cancelled' }, undefined],
  ])('%j gives %s', (item, ring) => {
    expect(workAgentRing(item as never)).toBe(ring);
  });
});

describe('agentPose', () => {
  it('verified reuses done; only Tola has a waiting pose', () => {
    expect(agentPose('tola', 'verified')).toBe('/agents/tola-done.png');
    expect(agentPose('tola', 'waiting')).toBe('/agents/tola-waiting.png');
    expect(agentPose('chidi', 'waiting')).toBe('/agents/chidi-done.png');
    expect(agentPose('zainab', 'cant')).toBe('/agents/zainab-cant.png');
  });
});

describe('AgentStage', () => {
  it('a state already there on first draw is still: no arrival, no pose swap', () => {
    const { container } = render(<AgentStage agent="tola" state="waiting" />);
    const stage = container.querySelector('.cmp-stage')!;
    expect(stage.getAttribute('data-state')).toBe('waiting');
    expect(stage.classList.contains('is-arrived')).toBe(false);
    expect(container.querySelector('.is-entering, .is-leaving')).toBeNull();
    expect(container.querySelector('.cmp-stage__lamp')).not.toBeNull();
    expect(screen.getByAltText('Tola, needs a person').getAttribute('src')).toBe('/agents/tola-waiting.png');
  });

  it('a change on screen swaps the pose (old out, new in) and marks the arrival', () => {
    const { container, rerender } = render(<AgentStage agent="tola" state="working" />);
    expect(container.querySelector('.cmp-stage__dots')).not.toBeNull();
    rerender(<AgentStage agent="tola" state="cant" />);
    expect(container.querySelector('.cmp-stage')!.classList.contains('is-arrived')).toBe(true);
    expect(container.querySelector('.cmp-stage__pose.is-leaving')!.getAttribute('src')).toBe('/agents/tola-working.png');
    expect(container.querySelector('.cmp-stage__pose.is-entering')!.getAttribute('src')).toBe('/agents/tola-cant.png');
    expect(container.querySelector('.cmp-stage__dots')).toBeNull();
  });

  it('done then verified keeps the pose and pops the badge with a burst; a verified first draw has no burst', () => {
    const { container, rerender } = render(<AgentStage agent="chidi" state="done" />);
    expect(container.querySelector('.cmp-stage__badge')).toBeNull();
    rerender(<AgentStage agent="chidi" state="verified" />);
    expect(container.querySelector('.cmp-stage__badge')).not.toBeNull();
    expect(container.querySelectorAll('.cmp-stage__burst i')).toHaveLength(6);
    expect(container.querySelector('.is-entering, .is-leaving')).toBeNull();
    cleanup();
    const first = render(<AgentStage agent="chidi" state="verified" />);
    expect(first.container.querySelector('.cmp-stage__badge')).not.toBeNull();
    expect(first.container.querySelector('.cmp-stage__burst')).toBeNull();
  });
});

describe('AgentStateLine', () => {
  it('tone by state; rises only on a change; a new detail rolls', () => {
    const { container, rerender } = render(<AgentStateLine state="working" title="Working on it" detail="Waiting to start" />);
    const line = () => container.querySelector('.cmp-agentstate')!;
    expect(line().className).toBe('cmp-agentstate cmp-agentstate--agent');
    expect(container.querySelectorAll('.cmp-agentstate__dots i')).toHaveLength(3);
    rerender(<AgentStateLine state="working" title="Working on it" detail="Started 12:00" />);
    expect(container.querySelector('.cmp-agentstate__detail')!.className).toContain('is-rolled');
    expect(line().classList.contains('is-arrived')).toBe(false);
    rerender(<AgentStateLine state="waiting" title="Needs you" detail="Check the draft below" />);
    expect(line().className).toContain('cmp-agentstate--person');
    expect(line().classList.contains('is-arrived')).toBe(true);
    expect(screen.getByRole('status').textContent).toContain('Needs you');
  });
});

describe('AgentAvatar rings', () => {
  it('waiting draws the still ring; verified the tick, popped only when asked', () => {
    const { container } = render(
      <>
        <AgentAvatar agent="tola" state="waiting" />
        <AgentAvatar agent="chidi" state="verified" />
        <AgentAvatar agent="zainab" state="verified" pop />
      </>,
    );
    expect(container.querySelector('.psl-avatar-wrap.is-waiting img')).not.toBeNull();
    const ticks = container.querySelectorAll('.cmp-avatar-tick');
    expect(ticks).toHaveLength(2);
    expect(ticks[0].classList.contains('is-arrived')).toBe(false);
    expect(ticks[1].classList.contains('is-arrived')).toBe(true);
  });
});

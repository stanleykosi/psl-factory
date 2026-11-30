'use client';

// The composer for one conversation, with the source picker, the suggestion chips, the held microphone and the notes
// under it. The state is the caller's `useSend`. Suggestions only fill the box; nothing here sends by itself.
import { AGENTS, Button, Composer } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { PLACEHOLDER, SETUP_MISSING, SETUP_MISSING_DETAIL, WAIT_FOR_ANSWER } from './labels';
import { SourcePicker } from './SourcePicker';
import type { AgentName, Conversation } from './types';
import type { useSend } from './useSend';

export function ComposerBar({ agent, conversation, send, pathname }: { agent: AgentName; conversation: Conversation; send: ReturnType<typeof useSend>; pathname: string }) {
  if (send.signedOut) return <SignedOutState pathname={pathname} />;
  if (send.restricted) {
    return (
      <div className="as__composer">
        <p className="psl-hint" role="status">
          You can’t ask questions in this conversation.
        </p>
      </div>
    );
  }
  const labelOf = (key: string) => conversation.available_sources.find((s) => s.key === key)?.label ?? 'Source';
  return (
    <div className="as__composer">
      {send.setup && (
        <p className="psl-hint as-setup" role="status">
          <strong>{SETUP_MISSING}</strong> {SETUP_MISSING_DETAIL}
        </p>
      )}
      {conversation.question_options.length > 0 && (
        <ul className="as-options" aria-label="Suggested questions">
          {conversation.question_options.map((option) => (
            <li key={option}>
              <Button kind="secondary" size="sm" onClick={() => send.setText(option)}>
                {option}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Composer
        agentName={AGENTS[agent].name}
        value={send.text}
        onChange={send.setText}
        onSend={() => void send.send()}
        canSend={send.canSend}
        busy={send.busy}
        placeholder={PLACEHOLDER[agent]}
        error={
          send.error && (
            <>
              {send.error}
              {send.unsure && (
                <>
                  {' '}
                  <Button kind="secondary" size="sm" onClick={() => void send.send()} disabled={!send.canSend}>
                    Ask again
                  </Button>
                </>
              )}
            </>
          )
        }
        chips={send.sources.map((key) => ({ id: key, label: labelOf(key) }))}
        onRemoveChip={send.toggleSource}
        toolbar={<SourcePicker available={conversation.available_sources} selected={send.sources} onToggle={send.toggleSource} />}
        images={send.images}
        onAttach={send.attach}
        onRemoveImage={send.removeImage}
        heldMic
      />
      {send.working && !send.pending && (
        <p className="psl-hint" role="status">
          {WAIT_FOR_ANSWER}
        </p>
      )}
    </div>
  );
}

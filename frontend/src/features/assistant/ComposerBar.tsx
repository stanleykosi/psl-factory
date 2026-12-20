'use client';

import { useState, type RefObject } from 'react';

import { AGENTS, Button, Composer } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { PLACEHOLDER, SETUP_MISSING, SETUP_MISSING_DETAIL, WAIT_FOR_ANSWER } from './labels';
import { questionsOnly } from './model';
import { SlashMenu } from './SlashMenu';
import { SourcePicker } from './SourcePicker';
import type { AgentName, Conversation } from './types';
import type { useSend } from './useSend';

export function ComposerBar({ agent, inputRef, conversation, send, pathname, loadSources, documents, allowDocuments, onStop, stopping }: {
  agent: AgentName;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  conversation?: Conversation;
  send: ReturnType<typeof useSend>;
  pathname: string;
  loadSources?: () => Promise<Conversation | undefined>;
  documents?: boolean;
  allowDocuments?: boolean;
  onStop?: () => void;
  stopping?: boolean;
}) {
  const [slashDismissed, setSlashDismissed] = useState(false);
  if (send.signedOut) return <SignedOutState pathname={pathname} />;
  if (send.restricted) {
    return (
      <div className="as__composer">
        <p className="psl-hint" role="status">You can’t ask questions in this conversation.</p>
      </div>
    );
  }
  const labelOf = (key: string) => conversation?.available_sources.find((source) => source.key === key)?.label ?? 'Source';
  if (conversation && questionsOnly(conversation)) {
    const options = conversation.question_options;
    return (
      <div className="as__composer">
        {!options.length ? (
          <p className="psl-hint" role="status">There are no approved questions for this payroll report.</p>
        ) : (
          <>
            <div className="as-options" role="group" aria-label="Payroll questions">
              {options.map((option) => (
                <Button
                  key={option} kind="bare" className="as-prompt" disabled={send.busy}
                  aria-pressed={send.text === option} onClick={() => send.setText(option)}
                >
                  {option}
                </Button>
              ))}
            </div>
            <div className="as-question-actions">
              <span className="psl-hint">{send.working ? WAIT_FOR_ANSWER : 'Choose a payroll question, then press Send.'}</span>
              <Button disabled={send.busy || !send.canSend || !options.includes(send.text)} busy={!!send.pending} onClick={() => void send.send()}>Send</Button>
            </div>
          </>
        )}
        {send.setup && <p className="psl-hint" role="status">{SETUP_MISSING}</p>}
        {send.error && <p className="psl-error" role="alert">{send.error}</p>}
      </div>
    );
  }
  const prompt = conversation?.messages.length ? `Reply to ${AGENTS[agent].name}…` : PLACEHOLDER[agent];
  const handleTextChange = (next: string) => {
    if (slashDismissed && (!next.startsWith('/') || next === '/')) setSlashDismissed(false);
    send.setText(next);
  };
  return (
    <div className="as__composer">
      {send.setup && (
        <p className="psl-hint as-setup" role="status">
          <strong>{SETUP_MISSING}</strong> {SETUP_MISSING_DETAIL}
        </p>
      )}
      {!documents && !send.busy && !slashDismissed && send.text.startsWith('/') && (
        <SlashMenu
          agent={agent}
          value={send.text}
          inputRef={inputRef}
          onPick={(chosen) => {
            setSlashDismissed(false);
            send.setText(chosen);
            inputRef.current?.focus();
          }}
          onDismiss={() => setSlashDismissed(true)}
        />
      )}
      <Composer
        agentName={AGENTS[agent].name}
        inputRef={inputRef}
        value={send.text}
        onChange={handleTextChange}
        onSend={() => void send.send()}
        canSend={send.canSend}
        busy={send.busy}
        placeholder={send.images.length > 0 ? 'Add a note about the files…' : prompt}
        error={send.error}
        chips={send.sources.map((key) => ({ id: key, label: labelOf(key) }))}
        onRemoveChip={send.toggleSource}
        toolbar={conversation && loadSources && !documents
          ? <SourcePicker available={conversation.available_sources} selected={send.sources} onToggle={send.toggleSource} onLoad={loadSources} />
          : <span className="as-shortcut">{documents ? 'Up to 3 files · 5 MB each' : 'Enter to send · / for quick commands'}</span>}
        images={send.images}
        onAttach={conversation ? send.attach : undefined}
        onRemoveImage={send.removeImage}
        dictation
        documents={documents}
        allowDocuments={allowDocuments}
      />
      {conversation && send.working && !send.pending && (
        <div className="as-wait-bar" role="status">
          <p className="psl-hint as-wait">{WAIT_FOR_ANSWER}</p>
          {onStop && (
            <Button kind="secondary" size="sm" busy={stopping} busyLabel="Stopping…" onClick={onStop}>
              Stop
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

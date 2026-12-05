'use client';

// New conversation (POST /assistant/conversations): only the agent is chosen. The conversation is open across every
// project the person may read for that agent (scope department, "All your projects"); a question that names a project is
// answered for it, a general one across all of them. One press is one request; the key is made on the press and reused
// for a retry of the same choice.
import { useRouter } from 'next/navigation';
import { useRef, useState } from 'react';

import { AGENTS, Button, Drawer, Segmented } from '@/components';

import { createConversation } from './api';
import { NEW_REFUSED, OPEN_DETAIL } from './labels';
import type { AgentName } from './types';

const UNSURE = 'We couldn’t confirm the conversation was created. Press Start again; it will not be made twice.';

export function NewConversation({ agents, preset, onClose, onCreated }: {
  agents: AgentName[];
  preset?: { agent?: AgentName };
  onClose: () => void;
  onCreated: () => void;
}) {
  const router = useRouter();
  const [agent, setAgent] = useState<AgentName | undefined>(preset?.agent && agents.includes(preset.agent) ? preset.agent : agents[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const writing = useRef(false);
  const attempt = useRef<{ key: string; signature: string }>(undefined);

  async function start() {
    if (writing.current || !agent) return;
    writing.current = true;
    setBusy(true);
    setError(undefined);
    if (attempt.current?.signature !== agent) attempt.current = { key: crypto.randomUUID(), signature: agent };
    try {
      const result = await createConversation({ agent, idempotency_key: attempt.current.key, scope: 'department' });
      if (result.kind === 'ok') {
        attempt.current = undefined;
        onCreated();
        onClose();
        router.push(`/assistant/${encodeURIComponent(result.data.conversation_id)}`);
        return;
      }
      if (result.kind === 'unsure') return setError(UNSURE);
      if (result.error.kind === 'forbidden') return setError(NEW_REFUSED);
      setError(result.error.fields[0]?.message ?? result.error.message);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }

  return (
    <Drawer
      title="New conversation"
      onClose={onClose}
      footer={
        <Button block busy={busy} busyLabel="Starting…" disabled={!agent} onClick={() => void start()}>
          Start conversation
        </Button>
      }
    >
      <div className="as-new">
        <Segmented label="Talk to" value={agent} onChange={setAgent} options={agents.map((a) => ({ value: a, label: AGENTS[a].name }))} />
        <p className="psl-hint">{OPEN_DETAIL}</p>
        {error && (
          <p className="psl-error" role="alert">
            {error}
          </p>
        )}
      </div>
    </Drawer>
  );
}

'use client';

// New conversation (POST /assistant/conversations): an agent, a project (always chosen, A-29) and a "Whole department"
// switch. Department scope still sends the chosen project as its anchor; the server decides who may use it and its refusal
// is shown as it is. One press is one request; the key is made on the press and reused for a retry of the same choice.
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';

import { AGENTS, Button, Checkbox, Drawer, Loading, Segmented, Select } from '@/components';

import { createConversation, fetchProjects } from './api';
import { DEPARTMENT_REFUSED, NEW_REFUSED } from './labels';
import type { AgentName } from './types';

type Project = { case_id: string; title: string };
const UNSURE = 'We couldn’t confirm the conversation was created. Press Start again; it will not be made twice.';

export function NewConversation({ agents, preset, onClose, onCreated }: {
  agents: AgentName[];
  preset?: { agent?: AgentName; caseId?: string };
  onClose: () => void;
  onCreated: () => void;
}) {
  const router = useRouter();
  const [agent, setAgent] = useState<AgentName | undefined>(preset?.agent && agents.includes(preset.agent) ? preset.agent : agents[0]);
  const [caseId, setCaseId] = useState<string | undefined>(preset?.caseId);
  const [department, setDepartment] = useState(false);
  const [projects, setProjects] = useState<Project[] | 'loading' | 'error'>('loading');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const writing = useRef(false);
  const attempt = useRef<{ key: string; signature: string }>(undefined);

  useEffect(() => {
    let live = true;
    fetchProjects().then(
      (data) => live && setProjects(data.items.map(({ case_id, title }) => ({ case_id, title }))),
      () => live && setProjects('error'),
    );
    return () => {
      live = false;
    };
  }, []);

  const scope = department ? 'department' : 'project';
  const ready = Boolean(agent && caseId);

  async function start() {
    if (writing.current || !agent || !caseId) return;
    writing.current = true;
    setBusy(true);
    setError(undefined);
    const signature = `${agent}|${caseId}|${scope}`;
    if (attempt.current?.signature !== signature) attempt.current = { key: crypto.randomUUID(), signature };
    try {
      const result = await createConversation({ agent, case_id: caseId, idempotency_key: attempt.current.key, scope });
      if (result.kind === 'ok') {
        attempt.current = undefined;
        onCreated();
        onClose();
        router.push(`/assistant/${encodeURIComponent(result.data.conversation_id)}`);
        return;
      }
      if (result.kind === 'unsure') return setError(UNSURE);
      const { kind, message } = result.error;
      if (kind === 'forbidden') return setError(department ? DEPARTMENT_REFUSED : NEW_REFUSED);
      setError(result.error.fields[0]?.message ?? message);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }

  const options = projects === 'loading' || projects === 'error' ? [] : projects.map((p) => ({ value: p.case_id, label: p.title }));
  // A project chosen elsewhere (the preselected one) that is not in the first page still shows under its own words.
  return (
    <Drawer
      title="New conversation"
      onClose={onClose}
      footer={
        <Button block busy={busy} busyLabel="Starting…" disabled={!ready} reason={ready ? undefined : 'Choose a project first.'} onClick={() => void start()}>
          Start conversation
        </Button>
      }
    >
      <div className="as-new">
        <Segmented
          label="Talk to"
          value={agent}
          onChange={setAgent}
          options={agents.map((a) => ({ value: a, label: AGENTS[a].name }))}
        />
        {projects === 'loading' && <Loading>Loading projects…</Loading>}
        {projects === 'error' && <p className="psl-error" role="alert">We couldn’t load your projects. Close this and try again.</p>}
        {Array.isArray(projects) && (
          <Select label="Project" placeholder="Choose a project" options={options} value={caseId} onChange={setCaseId} />
        )}
        <Checkbox
          label="Whole department"
          detail="The assistant reads what the department rules allow. The project you chose is where the conversation is anchored."
          checked={department}
          onChange={(event) => setDepartment(event.target.checked)}
        />
        {error && (
          <p className="psl-error" role="alert">
            {error}
          </p>
        )}
      </div>
    </Drawer>
  );
}

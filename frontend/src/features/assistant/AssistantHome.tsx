'use client';

// /assistant: the chosen agent's home. The agent comes from `?agent=` only if E-ME lists it, else the first listed. A
// conversation needs no project (4 Dec 2026: it covers every project the person may read), so the home offers New
// conversation; `?project=<case id>` (a project's own entry point) opens the sheet. Nothing is written until the person
// starts the conversation.
/* eslint-disable @next/next/no-img-element -- fixed mascot assets from public/agents */
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useRef } from 'react';

import type { Me } from '@/api/types';
import { AGENTS, Button, EmptyState, useIsPhone } from '@/components';
import { usePhoneBack } from '@/shell/AppShell';
import { visibleDestinations } from '@/shell/destinations';

import { useAssistant } from './AssistantContext';
import { TalkTo } from './Chrome';
import { HOME_ABILITY, hello, NO_AGENTS } from './labels';
import { SidePanel } from './SidePanel';
import type { AgentName } from './types';

/** Phone bar: "← Home" and "N earlier", which opens the conversation list (the boards draw both in the bar). */
function PhoneHome({ home, count, onOpen }: { home: string; count: number; onOpen: () => void }) {
  usePhoneBack({ label: 'Home', href: home, note: count > 0 ? `${count} earlier` : undefined, onNote: onOpen });
  return null;
}

function Home() {
  const { me, agents } = useAssistant();
  const params = useSearchParams();
  const requested = params?.get('agent') as AgentName | null;
  const agent = requested && agents.includes(requested) ? requested : agents[0];

  if (!agent) {
    return (
      <div className="as__center">
        <h1 className="cmp-sr">Assistant</h1>
        <EmptyState title={NO_AGENTS} level={2}>
          Ask a Lead or Admin to check your access.
        </EmptyState>
      </div>
    );
  }
  return <HomeFor key={agent} agent={agent} me={me} project={params?.get('project') ?? undefined} />;
}

function HomeFor({ agent, me, project }: { agent: AgentName; me: Me; project?: string }) {
  const { agents, list, openNew, showList } = useAssistant();
  const router = useRouter();
  const phone = useIsPhone();
  const who = AGENTS[agent];
  // A project’s own entry point opens the sheet once; the conversation covers all the person’s projects.
  const opened = useRef(false);
  useEffect(() => {
    if (project && !opened.current) {
      opened.current = true;
      openNew({ agent });
    }
  }, [project, agent, openNew]);
  return (
    <>
      <div className="as__center">
        <PhoneHome home={visibleDestinations(me.destinations)[0]?.href ?? '/my-work'} count={list.state.status === 'ready' ? list.state.items.length : 0} onOpen={showList} />
        <TalkTo agents={agents} selected={agent} onPick={(next) => router.replace(`/assistant?agent=${next}`, { scroll: false })} />
        <section className="as__home" aria-label="Start a conversation">
          <img className="as__idle" src={`/agents/${agent}-idle.png`} alt={`${who.name}, the ${who.role}, standing and ready`} />
          <h1 className="as__hello">{hello(agent, me.name.split(' ')[0])}</h1>
          <p className="as__can">{HOME_ABILITY[agent]}</p>
          <Button size="lg" onClick={() => openNew({ agent })}>
            New conversation
          </Button>
          {phone && <p className="as__note">Agents use only records you can see. They draft, read and explain; they cannot approve, send, pay or change a record.</p>}
        </section>
      </div>
      {!phone && <SidePanel agent={agent} state="idle" status={`${who.name} is ready.`} scope={undefined} />}
    </>
  );
}

export function AssistantHome() {
  return (
    <Suspense fallback={null}>
      <Home />
    </Suspense>
  );
}

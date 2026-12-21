'use client';

// /assistant: the chosen agent's home. The agent comes from `?agent=` only if E-ME lists it, else the first listed. A
// conversation needs no project (4 Dec 2026: it covers every project the person may read), so the home offers New
// conversation; `?project=<case id>` (a project's own entry point) opens the sheet. Nothing is written until the person
// starts the conversation.
/* eslint-disable @next/next/no-img-element -- fixed mascot assets from public/agents */
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useEffect, useRef, useTransition } from 'react';

import type { Me } from '@/api/types';
import { AGENTS, Button, BusySquares, EmptyState, Icon, useIsPhone, type IconName } from '@/components';
import { usePhoneBack } from '@/shell/AppShell';
import { visibleDestinations } from '@/shell/destinations';
import { processPrompt } from '@/shell/staffHref';

import { useAssistant } from './AssistantContext';
import { TalkTo } from './Chrome';
import { ComposerBar } from './ComposerBar';
import { CHECKING_DELIVERY, HOME_ABILITY, hello, NO_AGENTS } from './labels';
import { SidePanel } from './SidePanel';
import type { AgentName } from './types';
import { useSend } from './useSend';

type Starter = { title: string; prompt: string; icon: IconName; read?: boolean };
const suggestions: Record<AgentName, Starter[]> = {
  chidi: [
    { title: 'My priorities', prompt: 'What do I have left to do?', icon: 'check', read: true },
    { title: 'QuickBooks', prompt: 'What can you see in QuickBooks?', icon: 'search', read: true },
    { title: 'Prepare a report', prompt: 'Generate a report for me', icon: 'doc' },
    { title: 'Invoices', prompt: 'Review my invoices', icon: 'cal' },
  ],
  tola: [
    { title: 'My priorities', prompt: 'What do I have left to do?', icon: 'check', read: true },
    { title: 'Available work', prompt: 'What can I start?', icon: 'search', read: true },
    { title: 'Weekly update', prompt: 'Start a weekly client report', icon: 'cal' },
    { title: 'Meeting notes', prompt: 'Draft meeting minutes', icon: 'doc' },
  ],
  zainab: [],
  ops: [
    { title: 'System health', prompt: 'Run a full system health check across the factory.', icon: 'check', read: true },
    { title: 'Recent audit log', prompt: 'Show the recent audit trail across the organisation for the last 7 days.', icon: 'search', read: true },
    { title: 'Stuck or held work', prompt: 'Check for any stuck assistant turns, held background jobs, or waiting work.', icon: 'doc', read: true },
    { title: 'Policies & roles', prompt: 'Audit organisation policies and active staff roles.', icon: 'cal', read: true },
  ],
};

/** Phone bar: "← Home" and "N earlier", which opens the conversation list (the boards draw both in the bar). */
function PhoneHome({ home, count, onOpen }: { home: string; count: number; onOpen: () => void }) {
  usePhoneBack({ label: 'Home', href: home, note: count > 0 ? `${count} earlier` : 'History', onNote: onOpen });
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
  const project = params?.get('project') ?? undefined;
  const prompt = params && !project ? processPrompt(agent, params) : '';
  return <HomeFor key={agent + prompt} agent={agent} me={me} project={project} prompt={prompt} />;
}

function HomeFor({ agent, me, project, prompt }: { agent: AgentName; me: Me; project?: string; prompt: string }) {
  const { agents, list, openNew, showList, handoff } = useAssistant();
  const router = useRouter();
  const phone = useIsPhone();
  const who = AGENTS[agent];
  const input = useRef<HTMLTextAreaElement>(null);
  const [navigating, startTransition] = useTransition();
  const send = useSend({
    home: {
      agent,
      initialText: prompt,
      prepare: (id) => router.prefetch('/assistant/' + encodeURIComponent(id)),
      open: (row, message) => {
        if (message && row.agent === agent) {
          handoff?.({ ...row, messages: [message], last_status: message.status, earlier_before: null, available_sources: [], question_options: [] });
        }
        startTransition(() => router.push('/assistant/' + encodeURIComponent(row.conversation_id)));
      },
    },
    listChanged: list.refresh,
    working: navigating,
  });
  function choose(starter: Starter) {
    const field = input.current;
    if (field?.readOnly || send.busy) return;
    if (starter.read && !send.text.trim()) {
      void send.askAgain(starter.prompt);
      return;
    }
    send.setText(starter.prompt);
    field?.focus();
  }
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
        <PhoneHome home={visibleDestinations(me.destinations)[0]?.href ?? '/my-work'} count={!list.history.archived && list.state.status === 'ready' ? list.state.items.length : 0} onOpen={showList} />
        <TalkTo agents={agents} selected={agent} onPick={(next) => router.replace(`/assistant?agent=${next}`, { scroll: false })} />
        <section className="as__home" aria-label="Start a conversation">
          <div className="as-homebody">
            <div className="as-welcome">
              <div>
                <p className="as-kicker">{who.name} · {who.role}</p>
                <h1 className="as__hello">{hello(agent, me.name?.trim().split(/\s+/)[0] ?? '')}</h1>
                <p className="as__can">{HOME_ABILITY[agent]}</p>
              </div>
              {agent === 'ops' ? (
                <svg className="as__idle" width="92" height="92" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
                  <path d="M12 2L4 5v6c0 5.5 3.4 9.7 8 11 4.6-1.3 8-5.5 8-11V5l-8-3z" />
                  <path d="M9 12l2 2 4-4" />
                </svg>
              ) : (
                <img className="as__idle" src={'/agents/' + agent + '-idle.png'} alt="" />
              )}
            </div>
            {agent !== 'zainab' && (
              <>
                <ComposerBar agent={agent} inputRef={input} send={send} pathname="/assistant" />
                {send.pending && (
                  <div role="status" className="as-opening"><BusySquares />
                    {send.pending.phase === 'checking' ? CHECKING_DELIVERY : `Sending your question to ${who.name}…`}
                  </div>
                )}
                <div className="as-starters" role="group" aria-label="Try a question">
                  {suggestions[agent].map((item) => {
                    const immediate = item.read && !send.text.trim();
                    return (
                      <Button key={item.title} kind="bare" className="as-starter" disabled={send.busy} onClick={() => choose(item)}>
                        <Icon name={item.icon} />
                        <span>
                          <strong>{item.title}</strong>
                          <span>{item.prompt}</span>
                        </span>
                        <span className="as-starter__mode">{immediate ? 'Ask' : 'Edit'} <Icon name="chev-r" /></span>
                      </Button>
                    );
                  })}
                </div>
              </>
            )}
            {(phone || agent === 'zainab') && (
              <Button kind={agent === 'zainab' ? 'primary' : 'text'} size="sm" onClick={() => openNew({ agent })} disabled={send.busy}>
                New conversation
              </Button>
            )}
          </div>
        </section>
      </div>
      {!phone && <SidePanel agent={agent} pose="idle" />}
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

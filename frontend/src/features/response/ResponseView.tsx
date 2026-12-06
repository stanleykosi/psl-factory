'use client';

// SCR-16 record a response (/work/[id]/respond?task=<task id>). The only switches are the task's you_can_act,
// the presence of its response block and its variant, all from E-WORK-ITEM; nothing from /me decides what is
// offered (INV-ACCESS). Times are WAT. No SAMPLE DATA tag: the boards draw none.
import type { ComponentProps } from 'react';
import Link from 'next/link';
import type { ReactNode } from 'react';

import { Button, formatClock, formatDayMonth, useIsPhone, useToastWhen, PageGate } from '@/components';
import { usePhoneBack } from '@/shell/AppShell';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';
import { WarningIcon } from '@/shell/icons';
import { RfpFrame } from '@/features/rfp/RfpFrame';
import { currentStationIndex } from '@/features/work-item/labels';
import { NoAccessState, WorkErrorCard } from '@/features/work-item/WorkItemStates';

import type { Recorded, ResponseTask, ResponseWorkItem, TaskResponse } from './contract';
import { InfoIcon } from './icons';
import { plural, RECORDABLE } from './labels';
import { AgentAside, ClientResponseForm, SowSignatureForm } from './ResponseForm';
import { TeamInputForm } from './TeamInputForm';
import { findTask, teamInputOpen, useResponse, type Notice } from './useResponse';

import '@/features/work-item/work-item.css';
import './response.css';
import '@/features/rfp/rfp.css';

const work = (id: string) => `/work/${encodeURIComponent(id)}`;

/** Whether this page records the task's response: you can act, its variant is one this page records, and team input has teams and an action. */
function recordable(task: ResponseTask | undefined, response: TaskResponse | undefined): response is TaskResponse {
  if (!task?.you_can_act || !response || !RECORDABLE.has(response.variant)) return false;
  return response.variant !== 'team_input' || teamInputOpen(response);
}

function Crumb({ item, response }: { item: ResponseWorkItem; response: TaskResponse }) {
  const project = response.context?.project;
  const document = response.context?.document;
  if (project) {
    return (
      <p className="psl-crumb resp-crumb">
        <Link href="/projects">PROJECTS</Link> / {project.title.toUpperCase()}
        {document && ` / DOCUMENTS / ${document.reference.toUpperCase()}`}
      </p>
    );
  }
  const current = currentStationIndex(item.stations);
  const station = current >= 0 ? ` · STATION ${current + 1} OF ${item.stations.length}` : '';
  return (
    <p className="psl-crumb resp-crumb">
      <Link href="/my-work">QUEUE</Link> / {item.line.toUpperCase()} / {item.reference.toUpperCase()}
      {station}
    </p>
  );
}

function Warning({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="psl-callout psl-callout--warning resp-retry" role="alert">
      <WarningIcon />
      <span>{children}</span>
      {action}
    </div>
  );
}

/** Notices that belong at the top of the page (stale, uncertain, unconfirmed). */
function PageNotice({ notice, onRecheck }: { notice: Notice | null; onRecheck: () => void }) {
  if (notice?.kind === 'stale') {
    return <Warning>This changed while you were recording. We&rsquo;ve reloaded it. Check the details and record again.</Warning>;
  }
  if (notice?.kind === 'uncertain') {
    return <Warning>We couldn&rsquo;t confirm your response was recorded. We&rsquo;ve reloaded this item so you can see whether it was.</Warning>;
  }
  if (notice?.kind === 'unconfirmed') {
    return (
      <Warning
        action={
          <Button kind="secondary" size="sm" disabled={notice.checking} onClick={onRecheck}>
            {notice.checking ? 'Checking…' : 'Try again'}
          </Button>
        }
      >
        We couldn&rsquo;t confirm whether your response was recorded, and couldn&rsquo;t reload to check. Record stays off. Try again reloads the item;
        it doesn&rsquo;t send your response again.
      </Warning>
    );
  }
  return null;
}

/** Notices that sit just above Record (the server's 422 or 403 message, a failed claim). */
function FormNotice({ notice }: { notice: Notice | null }) {
  if (notice?.kind === 'problem') {
    return (
      <div className="psl-callout psl-callout--problem" role="alert">
        <WarningIcon />
        <span>{notice.message}</span>
      </div>
    );
  }
  if (notice?.kind === 'claim_failed') {
    return (
      <div className="psl-callout psl-callout--warning" role="alert">
        <WarningIcon />
        <span>We couldn&rsquo;t get this ready. Try again.</span>
      </div>
    );
  }
  return null;
}

function NotOpen({ id }: { id: string }) {
  return (
    <section className="psl-empty resp-notopen" aria-labelledby="resp-notopen-title">
      <h2 id="resp-notopen-title">This response isn&rsquo;t open here</h2>
      <p>It may have been recorded already or moved. The work item shows where things stand.</p>
      <Link className="psl-btn psl-btn--secondary" href={work(id)}>
        Open the work item
      </Link>
    </section>
  );
}

/** "Client UAT sign-off for Lagoon Health, received by email on 11 Nov, recorded by Tunde Bello at 15:04 with 1 proof file." */
function recordedSentence(recorded: Recorded, response: TaskResponse | undefined): string {
  const channel = recorded.received_via
    ? (response?.channels?.find((c) => c.value === recorded.received_via)?.label ?? recorded.received_via).toLowerCase()
    : undefined;
  const day = recorded.responded_at ? formatDayMonth(recorded.responded_at) : undefined;
  const received = channel ? `received by ${channel}${day ? ` on ${day}` : ''}` : day ? `received on ${day}` : '';
  const by = `recorded by ${recorded.by.name} at ${formatClock(recorded.at)}`;
  const proof = recorded.proof_count !== undefined ? ` with ${plural(recorded.proof_count, 'proof file')}` : '';
  if (recorded.summary) return `${[recorded.summary, received, by].filter(Boolean).join(', ')}${proof}.`;
  const tail = [received, by].filter(Boolean).join(', ');
  return `${tail.charAt(0).toUpperCase()}${tail.slice(1)}${proof}.`;
}

function SuccessView({ id, before, task, recorded, next, responderId, station, fresh, phone }: {
  id: string;
  before: ResponseWorkItem;
  task: ResponseTask | undefined;
  recorded: Recorded | undefined;
  next: string[] | undefined;
  responderId: string | undefined;
  station: string | undefined;
  fresh: boolean;
  phone: boolean;
}) {
  const response = task?.response;
  const organisation = response?.responders.find((r) => r.id === responderId)?.organisation;
  const current = currentStationIndex(before.stations);
  const heading = station ?? (current >= 0 ? before.stations[current].name : (task?.title ?? before.title));
  const sentence = recorded ? recordedSentence(recorded, response) : undefined;
  // The result of the submit is a toast; the page below keeps the lasting record.
  useToastWhen(fresh ? (sentence ?? 'Response recorded.') : null, sentence ? 'Response recorded.' : undefined);
  return (
    <>
      {!phone && <p className="resp-eyebrow">{[before.reference, organisation].filter(Boolean).join(' · ').toUpperCase()}</p>}
      <h1 className="shell-title resp-title resp-title--tight resp-title--done">{heading}</h1>
      <div className="resp-success">
        <div className="resp-next">
          <strong>What was recorded</strong>
          <span>{sentence ?? 'The response is recorded in the work item’s history.'}</span>
        </div>
        {next && next.length > 0 && (
          <div className="resp-next">
            <strong>What happens next</strong>
            {next.map((line, i) => (
              <span key={i}>{line}</span>
            ))}
          </div>
        )}
        <p className="resp-footnote">Recorded responses can&rsquo;t be edited. If something is wrong, record a correction; both stay in the history.</p>
        {phone ? (
          <div className="psl-actionbar resp-phonebar">
            <Link className="psl-btn psl-btn--dark psl-btn--lg psl-btn--block" href="/my-work">
              Back to my queue
            </Link>
          </div>
        ) : (
          <p className="resp-back">
            <Link className="psl-btn psl-btn--dark psl-btn--lg psl-btn--block" href={work(id)}>
              Back to the work item
            </Link>
          </p>
        )}
      </div>
    </>
  );
}

function ResponseViewBody({ id, taskId }: { id: string; taskId: string | undefined }) {
  const flow = useResponse(id, taskId);
  const phone = useIsPhone();
  const { view, notice } = flow;
  const pathname = `${work(id)}/respond${taskId ? `?task=${encodeURIComponent(taskId)}` : ''}`;
  const open = view.kind === 'form' && recordable(flow.task, flow.response);
  // Team input on an RFP (F-18): the phone bar goes back to the RFP, as the SCR-16 team input board draws it.
  const rfpBack = open && flow.response?.variant === 'team_input' && view.item.rfp !== undefined;
  // The phone bar's way back, as the SCR-16 phone boards draw it: the form goes back to the queue, the SOW form
  // to its document and the success view (and anything else) to the work item. The reference sits at the bar's
  // right on the SOW form (the document's) and on success (the item's).
  const note =
    view.kind === 'done' ? view.before.reference : open && flow.response?.variant === 'sow_signature' ? flow.response.context?.document?.reference : undefined;
  usePhoneBack(
    open && flow.response?.variant === 'client_response'
      ? { label: 'Queue', href: '/my-work' }
      : rfpBack
        ? { label: 'RFP', href: work(id) }
        : { label: (open && flow.response?.context?.document?.label) || 'Work item', href: work(id), note },
  );

  if (view.kind === 'loading') return <LoadingState />;
  if (view.kind === 'error') {
    const { error } = view;
    if (error.kind === 'unauthenticated') return <SignedOutState pathname={pathname} />;
    if (error.kind === 'forbidden' || error.kind === 'not_found') return <NoAccessState />;
    return (
      <WorkErrorCard
        message="We couldn’t load this response form. Your work is safe; nothing was changed."
        error={error}
        onRetry={() => void flow.retry()}
      />
    );
  }
  const recheck = () => void flow.recheck();

  if (view.kind === 'done') {
    return (
      <div className="resp-page">
        <PageNotice notice={notice} onRecheck={recheck} />
        <SuccessView
          id={id}
          before={view.before}
          task={findTask(view.before, taskId)}
          recorded={view.recorded}
          next={view.next}
          responderId={view.responderId}
          station={view.station}
          fresh={view.fresh === true}
          phone={phone}
        />
      </div>
    );
  }

  const item = view.item;
  const task = flow.task;
  const response = flow.response;
  if (!task || !recordable(task, response)) {
    return (
      <div className="resp-page">
        <h1 className="shell-title resp-title">{task?.title ?? 'Record a response'}</h1>
        <PageNotice notice={notice} onRecheck={recheck} />
        <NotOpen id={id} />
      </div>
    );
  }

  const sow = response.variant === 'sow_signature';
  const formProps = {
    task,
    response,
    entries: flow.entries,
    setEntry: flow.setEntry,
    proof: flow.proof,
    busy: flow.busy,
    locked: notice?.kind === 'unconfirmed',
    phone,
    touched: flow.touched,
    onRecord: () => void flow.record(),
    notice: <FormNotice notice={notice} />,
  };
  const current = currentStationIndex(item.stations);

  if (response.variant === 'team_input') {
    const rfp = item.rfp;
    return (
      <div className={phone ? 'resp-page resp-page--phone' : 'resp-page'}>
        {phone ? (
          <h1 className="shell-title">Record team input</h1>
        ) : rfp ? (
          <RfpFrame id={id} item={item} rfp={rfp} fallback={task.title} />
        ) : (
          <header className="resp-header">
            <Crumb item={item} response={response} />
            <h1 className="shell-title resp-title">{task.title}</h1>
          </header>
        )}
        <PageNotice notice={notice} onRecheck={recheck} />
        <div className="resp-board">
          <div className="resp-main resp-main--team">
            <TeamInputForm {...formProps} heading={!phone} />
          </div>
          {!phone && response.intro && (
            <aside className="resp-aside resp-aside--team" aria-label="About team input">
              <div className="psl-callout psl-callout--info">
                <InfoIcon />
                <span>{response.intro}</span>
              </div>
            </aside>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={phone ? 'resp-page resp-page--phone' : 'resp-page'}>
      <header className="resp-header">
        {!phone && <Crumb item={item} response={response} />}
        <h1 className={sow ? 'shell-title resp-title resp-title--tight' : 'shell-title resp-title'}>{phone && sow && current >= 0 ? item.stations[current].name : task.title}</h1>
        {!phone && !sow && response.intro && <p className="resp-intro">{response.intro}</p>}
      </header>
      <PageNotice notice={notice} onRecheck={recheck} />
      <div className="resp-board">
        <div className="resp-main">{sow ? <SowSignatureForm {...formProps} /> : <ClientResponseForm {...formProps} />}</div>
        {!phone && !sow && <AgentAside response={response} />}
        {!phone && sow && response.intro && (
          <aside className="resp-aside" aria-label="About this signature">
            <div className="psl-callout psl-callout--info">
              <InfoIcon />
              <span>{response.intro}</span>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function ResponseView(props: ComponentProps<typeof ResponseViewBody>) {
  return <PageGate key={`${props.id}/${props.taskId}`}><ResponseViewBody {...props} /></PageGate>;
}

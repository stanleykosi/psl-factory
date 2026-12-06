'use client';

// SCR-53 management accounts intake (/projects/[caseId]/accounts): the project's submitted trial balances with their findings, the
// unit confirmation for a file that needs it, the start of the Management accounts line for an accepted source, and the form to
// submit a trial balance or a corrected file. Nothing is posted and no money moves. The page reads one list and decides nothing
// itself: the flags in the list say what each submission may do.
import { usePathname } from 'next/navigation';
import { type ComponentProps, useState } from 'react';

import { Breadcrumb, Button, Callout, PageTitle, Panel, useToastWhen, PageGate } from '@/components';
import { LoadingState, SignedOutState } from '@/shell/FrameStates';

import { newestFirst, TEXT } from './model';
import { SubmitForm } from './SubmitForm';
import { SubmissionCard } from './Submissions';
import { useIntake } from './useIntake';
import './accounts.css';

function AccountsIntakePageBody({ caseId }: { caseId: string }) {
  const pathname = usePathname();
  const intake = useIntake(caseId);
  // the currency the person last declared here: the units labels say "Naira" only for NGN
  const [currency, setCurrency] = useState<string | null>(null);
  // what a press did is a toast, said only from the re-read (D-151)
  useToastWhen(intake.notice?.kind === 'success' ? intake.notice.text : null);

  const header = (
    <>
      <div className="ai-crumb">
        <Breadcrumb items={[{ label: 'Projects', href: '/projects' }, { label: 'Management accounts' }]} current="Trial balances" />
      </div>
      <PageTitle size={34} phoneSize={22}>Management accounts</PageTitle>
      <p className="ai-sub-title">{TEXT.notPosted}.</p>
    </>
  );

  if (intake.signedOut) return <div className="ai-page"><SignedOutState pathname={pathname} /></div>;
  if (intake.read.status === 'loading') {
    return (
      <div className="ai-page">
        {header}
        <LoadingState />
      </div>
    );
  }
  if (intake.read.status === 'error') {
    const error = intake.read.error;
    return (
      <div className="ai-page">
        {header}
        {error.kind === 'not_found' || error.kind === 'forbidden' ? (
          <Callout kind="warning">{TEXT.unavailable}</Callout>
        ) : (
          <div className="ai-stack">
            <Callout kind="problem">We couldn’t load this page. Try again shortly.</Callout>
            <span>
              <Button kind="secondary" onClick={() => window.location.reload()}>
                Try again
              </Button>
            </span>
          </div>
        )}
      </div>
    );
  }

  const data = intake.read.data;
  const submissions = newestFirst(data.submissions);
  const submitScope = intake.pending === 'submit';
  const ops = {
    busy: intake.pending,
    locked: intake.locked,
    notice: intake.notice,
    started: intake.started,
    confirmUnits: intake.confirmUnits,
    startLine: intake.startLine,
    onCorrect: () => {
      const form = document.getElementById('accounts-submit');
      form?.scrollIntoView({ block: 'start' });
      form?.querySelector<HTMLElement>('input:not([type=file]),button')?.focus();
    },
  };

  return (
    <div className="ai-page">
      {header}
      <div className="ai-body">
        <div className="ai-main">
          <Panel head="Submissions" headingLevel={2} bodyClassName="ai-stack">
            {submissions.length === 0 ? (
              <p className="ai-line">{TEXT.noneYet}</p>
            ) : (
              <ul className="ai-list">
                {submissions.map((s) => (
                  <SubmissionCard key={s.id} s={s} intake={data} currency={currency} ops={ops} />
                ))}
              </ul>
            )}
          </Panel>
        </div>
        <div className="ai-aside">
          <Panel head="Submit a trial balance" headingLevel={2} bodyClassName="ai-stack">
            <SubmitForm
              caseId={caseId}
              intake={data}
              notice={intake.notice}
              busy={submitScope || intake.pending === 'file'}
              locked={intake.locked.has('submit') || intake.locked.has('file')}
              onUploaded={() => void intake.reload()}
              onRecord={intake.recordFile}
              onSubmit={async (form) => {
                const outcome = await intake.submit(form);
                if (outcome === 'sent') setCurrency(form.currency.trim());
                return outcome;
              }}
            />
          </Panel>
        </div>
      </div>
    </div>
  );
}

/** One skeleton for the page: it holds until every first read here has settled, then the page draws together. */
export function AccountsIntakePage(props: ComponentProps<typeof AccountsIntakePageBody>) {
  return <PageGate key={props.caseId}><AccountsIntakePageBody {...props} /></PageGate>;
}

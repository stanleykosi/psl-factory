'use client';

// F-103B: the cash forecast's own controls, drawn under its sections (the adapter's `Actions` slot): the verdict, actuals by month, the group rows and
// the uncertain-delivery recovery. What is drawn is what the forecast read lists (review roles, disclosure, jobs); the page has no rule about who may act,
// and the server answers the rest. Nothing is sent by loading, polling or navigating: every write is one press through useWorkCommand, and what it
// did is said from the re-read (the sections and the month), never from the answer to the press.
import { Callout, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import { ActualsForms } from './ActualsForms';
import { DisclosureForm } from './DisclosureForm';
import { groupReview, IDS, showsActuals, showsReview } from './forecastCommands';
import type { ForecastReadback } from './forecastAdapter';
import { RecoveryForms } from './RecoveryForms';
import { ReviewForm } from './ReviewForm';
import { useForecastEvidence } from './useForecastEvidence';

export function ForecastActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<ForecastReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const f = readback.forecast;
  const review = commands.find((c) => c.id === IDS.review || c.id === IDS.groupReview);
  const evidence = useForecastEvidence(ctx.workId, !!f && ((showsReview(f) && !groupReview(f)) || showsActuals(f)), readback);
  // D-151: what a press did is a toast, said from the re-read; only a problem stays on the page
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  if (!f) return null;

  const disclosure = commands.find((c) => c.id === IDS.disclosure);
  const notice = send.notice?.kind === 'error' ? send.notice : null;
  return (
    <div className="wr-actions">
      {review && f.review_roles.length > 0 && <ReviewForm key={review.id} send={send} command={review} roles={f.review_roles} decisions={f.decisions} group={groupReview(f)} evidence={evidence} />}
      {showsActuals(f) && <ActualsForms forecast={f} workId={ctx.workId} readback={readback} send={send} commands={commands} evidence={evidence} />}
      {disclosure && f.disclosure && (
        <DisclosureForm key={JSON.stringify([f.disclosure.configuration_id, f.disclosure.selected_rows, f.disclosure.selected_fields, f.disclosure.selected_metadata])} forecast={f} send={send} command={disclosure} />
      )}
      <RecoveryForms forecast={f} send={send} commands={commands} />
      {notice && (
        <Callout kind="problem">
          {notice.text}
          {notice.detail && <> {notice.detail}</>}
        </Callout>
      )}
    </div>
  );
}

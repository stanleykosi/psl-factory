'use client';

// F-104B: the duplicate, review, re-check and restart parts of the ledger source page (SCR-58 part 2), drawn around part 1's panel.
// Everything comes from three reads: part 1's incumbent-reference readback, this case's resolutions, and the work item's state.
// No role is read and nothing is chosen for the person. Every write is from a press; "proposed", "reviewed", "re-checked" and
// "restarted" are said only from the re-read, never from the 201. Amounts, dates and "LED-nnnn" labels are not served, so not drawn.
import { useEffect, useMemo, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, Skeleton, useToastWhen } from '@/components';
import { LedgerSourcePanel } from '@/features/ledger-source/LedgerSourcePanel';
import type { Readback } from '@/features/ledger-source/labels';
import { makeCommand, type CommandDescriptor, type LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand, WORK_COMMAND_TEXT, type CommandNotice } from '@/features/workspace/useWorkCommand';

import { IDS, RECHECK, RESTART, TEXT, type Verdict } from './labels';
import { ProposeFormView } from './ProposeForm';
import { ReasonFormView } from './ReasonForm';
import { ResolutionCard } from './ResolutionCard';
import { compareRows, lineageRow, packetsFor, proposeBody, reviewBody, type Claim, type Resolutions } from './resolutionModel';
import { useResolutions } from './useResolutions';
import { useResolutionWrites, type Notice } from './useResolutionWrites';

/** The words for a failed resolutions read (this block only; part 1's panel is not touched). */
function readText(error: ApiError): string {
  if (error.kind === 'not_found') return TEXT.unavailable;
  if (error.kind === 'forbidden') return TEXT.noAccess;
  if (error.kind === 'rate_limited' || error.kind === 'read_limited' || error.status === 503) return TEXT.shortly;
  if (error.kind === 'network') return error.message;
  return `We couldn’t load the resolutions. Nothing was changed.`;
}

/** Re-check and restart, described from the readback. The tokens are the read's own, never the work item's and never defaulted. */
export function resolutionCommands(r: Readback, ctx: { workId: number; state?: string }): CommandDescriptor[] {
  const url = `/api/v1/work/${ctx.workId}/incumbent-reference`;
  const tokens = { expected_revision: r.expected_revision, case_revision: r.case_revision };
  const out: CommandDescriptor[] = [];
  // an approved month opens again only when QuickBooks' figures change, so there is no re-check for Chidi's whole-month reading
  if (r.verified !== null && !r.month_reading) out.push(makeCommand({ id: IDS.recheck, label: 'Re-check', url, tokens, action: RECHECK, successStatuses: [201] }));
  if (ctx.state === 'cancelled') out.push(makeCommand({ id: IDS.restart, label: 'Restart', url, tokens, action: RESTART, successStatuses: [201] }));
  return out;
}

const NoticeCallout = ({ notice }: { notice: Notice | CommandNotice | null }) =>
  notice && (
    <Callout kind="problem">
      {notice.text}
      {notice.detail && <> {notice.detail}</>}
    </Callout>
  );

/** `bare`: the station page (finance/ledger-stations) draws the observe and review forms itself; only the duplicate, re-check and restart parts are drawn here. */
export function LedgerResolutionActions(props: LineActionsProps<Readback> & { bare?: boolean }) {
  const { readback, ctx, reload, onAccessLost } = props;
  const { state: read, load } = useResolutions(ctx.caseId);
  const writes = useResolutionWrites({ caseId: ctx.caseId, load, reload, onAccessLost });
  const data: Resolutions | null = read.status === 'ready' ? read.data : null;
  const claims: Claim[] = data?.claims ?? [];

  // re-check and restart: the shared sender (press lock, uncertain lock, re-read); its revision is the readback's
  const item = useMemo(() => ({ revision: readback.expected_revision, workId: ctx.workId }), [readback, ctx.workId]);
  const send = useWorkCommand({ item, reload, onAccessLost });
  const [command, setCommand] = useState<CommandNotice | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const awaiting = useRef<{ what: 'recheck' | 'restart'; revision: number } | null>(null);
  const [accepted, setAccepted] = useState(0);
  const commands = useMemo(() => resolutionCommands(readback, ctx), [readback, ctx]);
  const recheck = commands.find((c) => c.id === IDS.recheck);
  const restart = commands.find((c) => c.id === IDS.restart);

  useEffect(() => {
    const wait = awaiting.current;
    if (!wait || readback.expected_revision === wait.revision) return;
    awaiting.current = null;
    if (wait.what === 'recheck' && readback.verified === null) setSaid(TEXT.rechecked);
    if (wait.what === 'restart' && ctx.state !== 'cancelled') setSaid(TEXT.restarted);
    setResetKey((n) => n + 1);
  }, [readback, ctx.state, accepted]);
  useToastWhen(said ?? writes.done);

  async function sendReason(command: CommandDescriptor, what: 'recheck' | 'restart', reason: string) {
    setSaid(null);
    setCommand(null);
    const outcome = await send.run(command, { reason });
    if (outcome === 'sent') {
      awaiting.current = { what, revision: readback.expected_revision };
      setAccepted((n) => n + 1);
    }
  }
  const shown = send.notice?.kind === 'error' ? send.notice : command;
  const detail = shown && shown.text !== 'You can’t do this.' ? shown.detail : undefined;
  const lockOf = (id: string) => send.lockedReason(id);

  const lineage = lineageRow(readback, claims);
  const duplicate = readback.conflict_id !== null;
  const rejected = readback.latest_decision?.verdict === 'reject' && readback.can_observe;
  const rows = duplicate && data ? compareRows(readback, claims) : null;
  const packets = data ? packetsFor(data, readback) : [];

  return (
    <>
      <div className="wr-actions">
        {lineage && <p className="wr-line">{lineage}</p>}
        {duplicate && (
          <section className="wr-block" aria-label="Another capture exists">
            <p className="wr-line">{TEXT.duplicate}</p>
            {rows && (
              <>
                <h3 className="wr-head">Compare</h3>
                <p className="wr-line">
                  <strong>{TEXT.thisCapture}</strong> · {rows.mine}
                </p>
                <p className="wr-line">
                  <strong>{TEXT.otherCapture}</strong> · {rows.other ?? TEXT.hidden}
                </p>
              </>
            )}
          </section>
        )}
        {rejected && <p className="wr-line">{TEXT.rejected}</p>}
      </div>
      {!props.bare && <LedgerSourcePanel {...props} />}
      <div className="wr-actions">
        {read.status === 'loading' && <Skeleton widths={[60, 40]} />}
        {read.status === 'error' && (
          <Callout kind="warning">
            {readText(read.error)}{' '}
            <Button kind="secondary" size="sm" onClick={() => void load()}>
              Try again
            </Button>
          </Callout>
        )}
        {data && duplicate && (
          <ProposeFormView
            key={`propose-${writes.resetKey('propose')}`}
            data={data}
            thisId={readback.lineage_id}
            otherId={readback.conflict_id}
            idle={!writes.isBusy('propose')}
            busy={writes.isBusy('propose')}
            lock={writes.locked('propose', data.case_revision)}
            onPropose={(form) =>
              void writes.run({
                key: 'propose',
                kind: 'ledger_resolution',
                text: form.checked,
                before: data,
                build: (fresh, evidenceId) => proposeBody(fresh, form, evidenceId),
                landed: (after, fresh, created) =>
                  created !== null ? after.resolutions.some((p) => p.id === created) : after.resolutions.some((p) => p.reference === form.reference && !fresh.resolutions.some((q) => q.id === p.id)),
                done: TEXT.proposed,
                showForbidden: false,
              })
            }
          />
        )}
        {duplicate && <NoticeCallout notice={writes.notice('propose')} />}
        {data &&
          packets.map((p) => (
            <ResolutionCard
              key={`${p.id}-${writes.resetKey(`review-${p.id}`)}`}
              packet={p}
              claims={claims}
              idle={!writes.isBusy(`review-${p.id}`)}
              pending={writes.isBusy(`review-${p.id}`)}
              lock={writes.locked(`review-${p.id}`, data.case_revision)}
              notice={<NoticeCallout notice={writes.notice(`review-${p.id}`)} />}
              onReview={(verdict: Verdict, note) =>
                void writes.run({
                  key: `review-${p.id}`,
                  kind: 'ledger_resolution_review',
                  text: note,
                  before: data,
                  build: (fresh, evidenceId) => reviewBody(fresh, p.id, evidenceId, verdict),
                  landed: (after, fresh, created) => {
                    const now = after.resolutions.find((q) => q.id === p.id);
                    const was = fresh.resolutions.find((q) => q.id === p.id);
                    return !!now && (now.last_review_id === created || (now.last_review_id !== null && now.last_review_id !== (was?.last_review_id ?? null)));
                  },
                  done: TEXT.reviewed,
                  showForbidden: true,
                })
              }
            />
          ))}
        {recheck && (
          <ReasonFormView
            key={`recheck-${resetKey}`}
            command={recheck}
            title="Re-check this reference"
            note={TEXT.verified}
            idle={!send.busy}
            busy={send.pending === IDS.recheck}
            lock={lockOf(IDS.recheck) ?? (lockOf(IDS.restart) ? WORK_COMMAND_TEXT.lockedBeside : null)}
            onSend={(reason) => void sendReason(recheck, 'recheck', reason)}
          />
        )}
        {restart && (
          <ReasonFormView
            key={`restart-${resetKey}`}
            command={restart}
            title="Restart this work"
            note={TEXT.restartNote}
            idle={!send.busy}
            busy={send.pending === IDS.restart}
            lock={lockOf(IDS.restart) ?? (lockOf(IDS.recheck) ? WORK_COMMAND_TEXT.lockedBeside : null)}
            onSend={(reason) => void sendReason(restart, 'restart', reason)}
          />
        )}
        <NoticeCallout notice={shown ? { text: shown.text, detail } : null} />
      </div>
    </>
  );
}

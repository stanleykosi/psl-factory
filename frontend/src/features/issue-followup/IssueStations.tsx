'use client';

// 10 Dec 2026: the L06 "Log an issue" boards, one station at a time. 1 The issue (what was logged, read only: it is logged before this
// work starts), 2 Owner acknowledges and reports (the owner's update, or the PM recording the owner's reply), 3 Close (what happened
// so far; the closure log is the project's Issues page, where QA and the PM each log it). Which write is drawn is the follow-up read's
// flags (controls() in issueFollowupCommands.ts); the page has no rule about who may act. A past station reads the record and
// changes nothing. The board's fix date, "Not mine" and one-click close are not in the server's rules, so they are not drawn.
import Link from 'next/link';
import { useState, type ReactNode } from 'react';

import { AgentAvatar, formatDayTime, Tag, TextArea, useIsPhone } from '@/components';
import { ChoiceGroup, ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { Receipt, ReceiptProblem, StationLayout, type PrimaryAction, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { ProofSelect, TeamFields, type ProofList } from './IssueFields';
import { OwnerFormView } from './IssueForms';
import { emptyUpdate, FIX_KIND, LIMITS, NO_OWNERS, operationsFor, replyInputs, updateHeld, updateInputs, type UpdateForm } from './issueFollowupCommands';
import { MessagePanel } from './MessagePanel';
import { NOT_RECORDED, sections, type Readback } from './model';
import { useOwnerPicker } from './OwnerPicker';
import type { Panel } from './Press';

import './issue-stations.css';
import '@/features/stations/stations.css';

export type StationKey = 'investigate' | 'owner' | 'close';
const SEVERITIES = ['Low', 'Medium', 'High', 'Critical'].map((s) => ({ value: s, label: s }));
const first = (name: string) => name.split(' ')[0];

/** The station to show when the work page does not say (its tracking read is not in). */
export const stationOf = (r: Readback): StationKey => (r.followup.issue.status === 'Resolved' || r.followup.issue.status === 'Closed' ? 'close' : 'owner');

type ProofState = { proofs: ProofList; loading: boolean; failed: boolean };
export type Props = {
  readback: Readback;
  panel: Panel;
  show: { update: boolean; reply: boolean; assign: boolean; message: boolean };
  respond: CommandDescriptor | undefined;
  reply: CommandDescriptor | undefined;
  assign: CommandDescriptor | null;
  proofs: ProofState;
  owners: { id: number; name: string }[];
  ownerOpen: boolean;
  onOwnerOpen: () => void;
  uncertain: boolean;
  commands: CommandDescriptor[];
  problem: ReactNode;
  verified: boolean;
  caseId: string;
};

export function IssueStations(props: Props) {
  const viewed = useViewedStation();
  const station: StationKey = viewed === 'investigate' || viewed === 'owner' || viewed === 'close' ? viewed : stationOf(props.readback);
  const phone = useIsPhone();
  const { detail } = props.readback;
  const failed = 'error' in detail;
  const records = (
    <>
      {sections(props.readback).map((section) => (
        <SectionView key={section.key} section={section} level={3} />
      ))}
    </>
  );
  const reference = useReference([{ key: 'records', label: 'The issue’s records', body: records }]);
  return (
    <ReceiptProblem.Provider value={props.problem}>
    <div className="wr-actions">
      {station === 'investigate' && <IssueStation {...props} phone={phone} reference={reference.links} />}
      {station === 'owner' && <OwnerStation {...props} phone={phone} reference={reference.links} />}
      {station === 'close' && <CloseStation {...props} phone={phone} reference={reference.links} failed={failed} />}
      {reference.drawer}
    </div>
    </ReceiptProblem.Provider>
  );
}

type StationProps = Props & { phone: boolean; reference: ReactNode };

function Title({ phone, children, tola = true }: { phone: boolean; children: ReactNode; tola?: boolean }) {
  return (
    <span className="sl-work__who">
      {tola && <AgentAvatar agent="tola" size={32} />}
      {phone ? <span>{children}</span> : children}
    </span>
  );
}

// --- station 1: the issue ----------------------------------------------------------------------------------------------------

function IssueStation(props: StationProps) {
  const { readback, phone, reference } = props;
  const picker = useOwnerPicker(props);
  const f = readback.followup;
  const { issue, team } = f;
  const workbook = issue.follow_up?.from_workbook === true;
  const milestone = f.blocked_milestone?.name ?? f.blocked_planned_milestone?.name ?? null;
  const owner = team.assignment_id !== null && team.label ? team.label : null;
  const opened = issue.date_opened || issue.date_opened_text || (issue.opened_at ? formatDayTime(issue.opened_at) : NOT_RECORDED);
  const lines: ReceiptLine[] = [
    { key: 'severity', label: 'Severity', value: issue.severity ?? NOT_RECORDED },
    { key: 'area', label: 'Area', value: issue.module || NOT_RECORDED },
    { key: 'owner', label: 'Owner', value: owner ? first(owner) : 'No owner yet' },
    { key: 'milestones', label: 'Milestones touched', sub: milestone ?? undefined, value: milestone ? 1 : 0 },
  ];
  return (
    <StationLayout
      id="station-issue"
      label="The issue"
      title={<Title phone={phone}>{picker.field ? (phone ? <><strong>The issue.</strong> Choose its owner.</> : 'The issue · choose its owner') : phone ? <><strong>The issue as logged.</strong> Nothing to change here.</> : 'The issue as logged · read only'}</Title>}
      badge={issue.status ? <Tag tone="done">{issue.status.toUpperCase()}</Tag> : undefined}
      work={
        <>
          <ColHead title="What happened" note="Where it came from" />
          <FieldRow label="Came from" why={workbook ? 'This issue was read from the project’s issues workbook. The client edits it there; it is read only here.' : 'This issue was typed or pasted when it was logged.'}>
            <ChoiceGroup label="Where the issue came from" choices={[{ value: 'typed', label: 'Typed or pasted' }, { value: 'workbook', label: 'Project workbook' }]} value={workbook ? 'workbook' : 'typed'} onChange={() => undefined} readOnly />
          </FieldRow>
          <FieldRow label={workbook ? 'The client’s words' : 'The issue'} why="This is the description recorded with the issue. It is the source: nothing needs to be uploaded.">
            <RowText label="The issue">{issue.description || NOT_RECORDED}</RowText>
          </FieldRow>
          <FieldRow label="Date" why="The date the issue was opened.">
            <RowText label="Date">{opened}</RowText>
          </FieldRow>
          <ColHead title="Tola’s reading" note="As recorded" />
          <FieldRow label="Title" why="The title recorded with the issue.">
            <RowText label="Title">{issue.title}</RowText>
          </FieldRow>
          <FieldRow label="Severity" why="The severity the PM classified the issue with." note={issue.severity ? undefined : 'Not recorded'}>
            <ChoiceGroup label="Severity" choices={SEVERITIES} value={issue.severity} onChange={() => undefined} readOnly />
          </FieldRow>
          <FieldRow label="Area" why="The module the issue was logged against." note={issue.module ? undefined : 'Not recorded'}>
            <RowText label="Area">{issue.module || NOT_RECORDED}</RowText>
          </FieldRow>
          {picker.field ?? (
            <FieldRow label="Owner" why="The owner is the person or team asked to acknowledge the issue and report.">
              <RowText label="Owner">{owner ?? 'No owner yet'}</RowText>
            </FieldRow>
          )}
          <FieldRow label="What it affects" why="A milestone the issue blocks, when one is recorded." note={milestone ? undefined : 'None recorded'}>
            <RowText label="What it affects">{milestone ?? 'No milestone is recorded as blocked'}</RowText>
          </FieldRow>
          <p className="st-foot">{workbook ? 'The workbook row is kept as the source. Nothing needs to be uploaded.' : 'What was typed is kept as the source. Nothing needs to be uploaded.'}</p>
        </>
      }
      receipt={
        <Receipt title="Issue · what is recorded" lines={lines} card={phone} summary={{ label: 'Severity', value: issue.severity ?? NOT_RECORDED }} action={picker.action} note={picker.action ? 'Records you and the time. Nothing to upload; the issue’s own record is the source.' : `The issue was recorded ${issue.opened_at ? formatDayTime(issue.opened_at) : 'when it was logged'}. The owner is asked to acknowledge it next.`} reference={reference}>
          <p className="sl-receipt__note">{issue.next_action}</p>
        </Receipt>
      }
    />
  );
}

// --- station 2: the owner acknowledges and reports ---------------------------------------------------------------------------

function OwnerStation(props: StationProps) {
  const { readback, panel, show, respond, reply, proofs, owners, assign, ownerOpen, onOwnerOpen, commands, uncertain, phone, reference } = props;
  const picker = useOwnerPicker(props);
  const f = readback.followup;
  const { issue, team } = f;
  const acknowledged = issue.acknowledged_at !== null;
  const mode: 'update' | 'reply' | null = show.update && respond ? 'update' : show.reply && reply ? 'reply' : null;
  const command = mode === 'update' ? respond : mode === 'reply' ? reply : undefined;
  const [form, setForm] = useState<UpdateForm>(() => emptyUpdate());
  const [edited, setEdited] = useState<string | null>(null);
  const effective = { ...form, nextAction: edited ?? f.next_action };
  const withTeam = mode === 'reply' || team.mode === 'team';
  const set = <K extends keyof UpdateForm>(key: K, value: UpdateForm[K]) => setForm((x) => ({ ...x, [key]: value }));
  const held = withTeam && proofs.loading ? 'Loading the proofs.' : withTeam && proofs.failed ? 'We couldn’t load the proofs. Reload the page to try again.' : updateHeld(effective, withTeam);
  const reason = command ? (command.disabledReason ?? panel.lockedReason(command.id) ?? held) : null;
  const press = async () => {
    if (!command || !mode || held !== null) return;
    const inputs = mode === 'update' ? updateInputs(effective, withTeam) : replyInputs(effective);
    if ((await panel.run(mode, command, inputs)) === 'sent') {
      setForm(emptyUpdate());
      setEdited(null);
    }
  };
  const action: PrimaryAction | undefined = command
    ? { label: mode === 'update' ? 'Post update' : 'Record the reply', onClick: () => void press(), reason, busy: panel.pending === command.id, busyLabel: 'Working…', disabled: panel.busy }
    : picker.action;
  const lines: ReceiptLine[] = [
    { key: 'logged', label: 'Logged', value: issue.opened_at ? formatDayTime(issue.opened_at) : NOT_RECORDED },
    { key: 'owner', label: 'Owner', value: team.assignment_id !== null && team.label ? first(team.label) : 'Not set' },
    { key: 'ack', label: 'Acknowledged', sub: issue.acknowledged_at ? formatDayTime(issue.acknowledged_at) : undefined, value: acknowledged ? 'Yes' : 'Not yet' },
    { key: 'status', label: 'Status', value: issue.status },
  ];
  const noOwner = team.assignment_id === null && issue.status !== 'Resolved' && issue.status !== 'Closed';
  return (
    <StationLayout
      id="station-owner"
      label="Acknowledge and report"
      title={<Title phone={phone}>{mode ? (phone ? <><strong>Your update.</strong> Tap a field to change it.</> : 'Your update · change anything') : 'The owner’s report'}</Title>}
      badge={<Tag tone={mode ? 'person' : 'waiting'}>{mode ? 'YOUR TURN · OWNER' : acknowledged ? 'ACKNOWLEDGED' : 'WAITING FOR THE OWNER'}</Tag>}
      work={
        <>
          <ColHead title="The issue" note="Read only" />
          <FieldRow label={issue.title} bare why="The issue as logged. It cannot be changed here.">
            <RowText label="The issue">
              <strong>{issue.title}</strong> · {[issue.severity, issue.module].filter(Boolean).join(' · ') || NOT_RECORDED} · {issue.opened_at ? `logged ${formatDayTime(issue.opened_at)}` : 'not dated'}
            </RowText>
          </FieldRow>
          {noOwner && !picker.field && <p className="st-foot">{[team.finding, f.next_action].filter(Boolean).join(' ')}</p>}
          {picker.field && (
            <>
              <ColHead title="Set the owner" note="The project’s PM" />
              {picker.field}
            </>
          )}
          {mode && command ? (
            <>
              <ColHead title="1 · Acknowledge" note="You have seen it" />
              <FieldRow label="This update" bare why="Acknowledge tells the PM you have it. Started and Progress update carry your report. Fixed tells the PM it is ready to confirm.">
                <ChoiceGroup label="Update type" choices={operationsFor(acknowledged).map((o) => ({ value: o.value, label: o.label }))} value={form.operation || null} onChange={(v) => set('operation', v)} readOnly={panel.busy} />
              </FieldRow>
              <ColHead title="2 · Report" note="Plain words" />
              <div className="st-add">
                <TextArea label="What you found" limit={LIMITS.note} value={form.note} disabled={panel.busy} onChange={(ev) => set('note', ev.target.value)} />
                <TextArea label="What will be done" limit={LIMITS.nextAction} value={effective.nextAction} disabled={panel.busy} onChange={(ev) => setEdited(ev.target.value)} />
                {withTeam && <TeamFields form={form} disabled={panel.busy} set={(key, value) => set(key, value)} />}
                <ProofSelect {...(form.operation === 'resolve' ? { ...proofs, proofs: proofs.proofs.filter((p) => p.kind === FIX_KIND) } : proofs)} optional={!withTeam && form.operation !== 'resolve'} fix={form.operation === 'resolve'} value={form.proof} onChange={(v) => set('proof', v)} disabled={panel.busy} />
              </div>
              <p className="st-foot">The fix date is not asked for here. PSL to confirm how a fix date is recorded.</p>
            </>
          ) : (
            <>
              <ColHead title="Where it stands" note={acknowledged ? 'Acknowledged' : 'Waiting'} />
              <FieldRow label="Status" bare why="The status as recorded on the issue.">
                <RowText label="Status">
                  <strong>{issue.status}</strong> · {f.next_action}
                </RowText>
              </FieldRow>
              <p className="st-foot">{team.finding || (acknowledged ? 'The owner has acknowledged the issue.' : 'Waiting for the issue’s owner to acknowledge it and report.')}</p>
            </>
          )}
          {show.assign && assign && (team.assignment_id !== null || f.assignment) && (
            <div className="st-add">
              <OwnerFormView panel={panel} command={assign} owners={owners} proofs={proofs} open={ownerOpen} onOpen={onOwnerOpen} assignment={f.assignment} />
              {owners.length === 0 && ownerOpen && !proofs.loading && !proofs.failed && <p className="wr-line">{NO_OWNERS}</p>}
            </div>
          )}
          {show.message && 'error' in readback.messages === false && (
            <div className="st-add">
              <MessagePanel messages={readback.messages as Exclude<Readback['messages'], { error: unknown }>} commands={commands} panel={panel} uncertain={uncertain} />
            </div>
          )}
        </>
      }
      receipt={
        <Receipt
          title="Report · updates as you change"
          lines={lines}
          card={phone}
          summary={{ label: 'Status', value: issue.status }}
          action={action}
          note={mode ? 'Records you and the time. The PM is asked to check it is resolved.' : picker.action ? 'Records you and the time. Nothing to upload; the issue’s own record is the source.' : 'Nothing to record on this station from you.'}
          reference={reference}
        >
          <p className="sl-receipt__note">If the report says a fix is later than needed, the PM is told before any milestone moves.</p>
        </Receipt>
      }
    />
  );
}

// --- station 3: close --------------------------------------------------------------------------------------------------------

function CloseStation({ readback, phone, reference, failed, caseId }: StationProps & { failed: boolean }) {
  const f = readback.followup;
  const { issue } = f;
  const timeline = 'error' in readback.detail ? [] : readback.detail.timeline;
  const closed = issue.status === 'Closed';
  const resolved = issue.status === 'Resolved' || closed;
  const mark = (ok: boolean) => <span className={ok ? 'st-line__mark' : 'st-line__mark st-line__mark--held'} aria-hidden="true">{ok ? '✓' : '·'}</span>;
  const lines: ReceiptLine[] = [
    { key: 'open', label: 'Open for', value: issue.age_days === null ? NOT_RECORDED : issue.age_days === 0 ? 'Today' : `${issue.age_days} days` },
    { key: 'status', label: 'Status', value: issue.status },
    { key: 'resolved', label: 'Resolved', value: issue.resolved_at ? formatDayTime(issue.resolved_at) : 'Not yet' },
    { key: 'closed', label: 'Closed on', value: issue.date_closed || issue.date_closed_text || 'Not yet' },
  ];
  return (
    <StationLayout
      id="station-close"
      label="Check it is resolved"
      title={<Title phone={phone}>{phone ? <><strong>Check it is resolved.</strong></> : 'Check it is resolved'}</Title>}
      badge={<Tag tone={closed ? 'done' : resolved ? 'person' : 'waiting'}>{closed ? 'CLOSED' : resolved ? 'READY TO CLOSE' : 'NOT RESOLVED YET'}</Tag>}
      work={
        <>
          <ColHead title="What happened so far" note={failed ? 'Not available' : `${timeline.length} entries`} />
          {failed && <p className="st-foot">The issue’s history could not be read. Nothing was changed.</p>}
          {timeline.map((row, i) => (
            <div key={`${row.kind}-${row.id ?? i}`} className="st-line">
              {mark(true)}
              <span className="st-line__body">
                <strong>{row.kind === 'acknowledgement' ? 'Owner acknowledged' : row.kind === 'state' ? 'Status changed' : row.kind === 'request' ? 'Update asked for' : 'Reminder'}</strong>
                {row.kind === 'state' && <span>{row.status}</span>}
              </span>
              <span className="st-line__when">{formatDayTime(row.at)}</span>
            </div>
          ))}
          <FieldRow label="Is it resolved?" why="The issue is resolved when its owner records a resolution. Closing then needs the closure log from QA and the PM.">
            <ChoiceGroup label="Is it resolved" choices={[{ value: 'yes', label: 'Resolved' }, { value: 'no', label: 'Not resolved' }]} value={resolved ? 'yes' : 'no'} onChange={() => undefined} readOnly />
          </FieldRow>
          <p className="st-foot">{closed ? 'The issue is closed and kept in the project history.' : resolved ? 'QA and the PM each log the closure on the project’s Issues page. The issue closes when both have.' : 'It goes back to the owner until a resolution is recorded.'}</p>
        </>
      }
      receipt={
        <Receipt title="Close · what is recorded" lines={lines} card={phone} summary={{ label: 'Status', value: issue.status }} note="Closing is the project’s closure log: QA and the PM each add their entry." reference={reference}>
          <p className="sl-receipt__note">
            <Link className="psl-link" href={`/projects/${caseId}/registers`}>
              Log the closure on the project’s Issues page
            </Link>
          </p>
          <p className="sl-receipt__note">{f.next_action}</p>
        </Receipt>
      }
    />
  );
}

'use client';

// F-112: the change page's own controls (the adapter's `Actions` slot): record a team's assessment, record a decision and record the
// authorisation. Which of them is drawn is the read's answer (`assessors`, each row's `verdicts`, `can_authorize`); the page has no rule
// about who may act. Sending, locking and error words are useWorkCommand's. Every press is one request, nothing is sent again by itself, and
// no word of "recorded", "approved" or "authorised" is drawn here: the sections say what the re-read shows. After an accepted write the
// controls stay off until a new read lands, so the next write never uses the old revisions. 10 Dec 2026 (L07 boards): the controls are
// drawn by the station pages (ChangeStations); this keeps the sending, the locks, the drafts and the confirmations.
import { useState } from 'react';

import { Button, Dialog } from '@/components';
import { ChangeDocumentReview } from '@/features/pmo-documents/DocumentReview';
import { StaffRecordForm } from '@/features/staff-records/StaffRecordForm';
import { StaffRecordsBlock } from '@/features/staff-records/StaffRecordsBlock';
import { RECORD_ID } from '@/features/staff-records/staffRecords';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { ReceiptProblem } from '@/features/work-item/live/StationLayout';

import { ChangeStations } from './ChangeStations';
import { FOLLOW_IDS } from './followSections';
import { authorizeInputs, decideHeld, decideInputs, IDS, proofLabel, TEXT, type Change, type Decider, type Readback, type Verdict } from './changeModel';

const VERDICT_WORDS: Record<Verdict, string> = { approve: 'Approve', return: 'Return', reject: 'Reject' };
type Draft = { note: string; evidence: string | undefined };
const NO_DRAFT: Draft = { note: '', evidence: undefined };

type Confirm = { kind: 'decide'; role: Decider['role']; verdict: Verdict } | { kind: 'authorize' };

export function ChangeActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const c: Change = readback.change;
  const byId = (id: string) => commands.find((x) => x.id === id);
  // the read an accepted write came from: nothing is sent from it again; a new read replaces it
  const [spent, setSpent] = useState<Change | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [commercial, setCommercial] = useState<string | undefined>();
  const [confirm, setConfirm] = useState<Confirm | null>(null);

  const locked = [...IDS, ...FOLLOW_IDS].some((id) => send.lockedReason(id) !== null);
  const blocked = (id: string) => spent === c ? TEXT.reading : send.lockedReason(id) ?? (locked ? TEXT.locked : null);
  const run = async (id: string, inputs: Record<string, unknown>) => {
    const command = byId(id);
    if (!command) return false;
    const outcome = await send.run(command, inputs);
    if (outcome === 'sent' || outcome === 'pending_verification') setSpent(c);
    return outcome === 'sent';
  };

  const draftOf = (role: string) => drafts[role] ?? NO_DRAFT;
  const setDraft = (role: string, patch: Partial<Draft>) => setDrafts((d) => ({ ...d, [role]: { ...(d[role] ?? NO_DRAFT), ...patch } }));
  const proofs: { value: string; label: string }[] = c.evidence.map((p) => ({ value: String(p.id), label: proofLabel(p) }));

  const sendDecision = (role: Decider['role'], verdict: Verdict) => {
    const d = draftOf(role);
    const choice = { role, verdict, note: d.note, evidence: d.evidence };
    if (decideHeld(c, choice) !== null) return;
    void run('change.decide', decideInputs(choice)).then((accepted) => {
      if (accepted) setDrafts((all) => ({ ...all, [role]: NO_DRAFT }));
    });
  };
  const pendingDecision = confirm?.kind === 'decide' ? confirm : null;
  const notice = send.notice;

  const staff = (
    <StaffRecordsBlock
      staff={readback.staff}
      form={(step) => <StaffRecordForm step={step} command={byId(RECORD_ID) ?? null} send={send} proofs={c.evidence.map((p) => ({ id: p.id, label: proofLabel(p) }))} blocked={blocked(RECORD_ID)} />}
    />
  );
  const problem = notice?.kind === 'error' ? (
    <>
      {notice.text}
      {notice.detail && <> {notice.detail}</>}
    </>
  ) : null;

  return (
    <ReceiptProblem.Provider value={problem}>
      <ChangeStations
        ctl={{
          rb: readback,
          commands,
          blocked,
          busy: send.busy,
          pending: send.pending,
          run,
          proofs,
          draftOf,
          setDraft,
          sendDecision,
          askDecision: (role, verdict) => setConfirm({ kind: 'decide', role, verdict }),
          commercial,
          setCommercial,
          askAuthorize: () => setConfirm({ kind: 'authorize' }),
          staff,
        }}
      />
      <ChangeDocumentReview kind="change" workId={ctx.workId} change={c} reload={reload} disabled={send.busy || locked || spent === c} />
      {locked && (
        <div className="wr-buttons">
          <Button kind="secondary" onClick={() => void reload()}>
            Check again
          </Button>
        </div>
      )}

      {pendingDecision && (
        <Dialog
          title={`${VERDICT_WORDS[pendingDecision.verdict]} for ${pendingDecision.role}`}
          actionLabel={VERDICT_WORDS[pendingDecision.verdict]}
          destructive={pendingDecision.verdict === 'reject'}
          onCancel={() => setConfirm(null)}
          onAction={() => {
            setConfirm(null);
            sendDecision(pendingDecision.role, pendingDecision.verdict);
          }}
        >
          <p>Your note goes with it:</p>
          <p className="wr-text">{draftOf(pendingDecision.role).note}</p>
        </Dialog>
      )}
      {confirm?.kind === 'authorize' && (
        <Dialog
          title="Record the authorisation"
          actionLabel="Record authorisation"
          onCancel={() => setConfirm(null)}
          onAction={() => {
            setConfirm(null);
            void run('change.authorize', authorizeInputs(c, commercial));
          }}
        >
          <p>{TEXT.authoriseCommits}</p>
          <p>{commercial !== undefined && c.authorization_choices.some((id) => String(id) === commercial) ? `Linked commercial item: #${commercial}.` : 'No commercial item is linked.'}</p>
        </Dialog>
      )}
    </ReceiptProblem.Provider>
  );
}

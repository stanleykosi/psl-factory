'use client';

// The versions of one rule (or one saved draft) and the review buttons the server returned (F-74). One button per returned action and
// none otherwise: nothing is worked out from the person's role. Each press asks first, sends one request, and says the outcome only
// from the re-read. A refusal (403, 422) leaves the version as it was; a lost answer locks the buttons until the list has been read again.
import { usePathname } from 'next/navigation';
import { useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Dialog, Tag } from '@/components';
import { SignedOutState } from '@/shell/FrameStates';

import { readVersions, reviewVersion, type Transition, type Version } from './api';
import { OutcomeNotice, type Notice } from './Notice';
import { useRead } from './read';
import { confirmText, stateWord, TRANSITION_LABELS } from './rules';
import { CHANGED, failureNotice, isUncertain, LOST, useSetupWrite } from './writes';

/** Pages read for one list; what was read is kept. */
const MAX_PAGES = 3;

export type Loaded = { caseRevision: number; items: Version[] };

/** The versions of a component (all components when none), or just the one saved draft, following `next_page`. */
export async function loadVersions(caseId: string, component?: string, only?: number): Promise<Loaded> {
  const first = await readVersions(caseId, component);
  const items = [...first.items];
  let next = first.next_page;
  for (let pages = 1; next !== null && pages < MAX_PAGES && (only === undefined || !items.some((v) => v.id === only)); pages += 1) {
    try {
      const page = await readVersions(caseId, component, next);
      items.push(...page.items);
      next = page.next_page;
    } catch {
      break;
    }
  }
  return { caseRevision: first.case_revision, items: only === undefined ? items : items.filter((v) => v.id === only) };
}

type ReviewBody = { case_revision: number; state_id: number; transition: Transition };
/** Where a page that reads its own versions loads them and sends a review (4 Dec 2026: Setup's pre-sale decisions). */
export type VersionSource = { load: () => Promise<Loaded>; review: (configurationId: number, body: ReviewBody) => Promise<unknown> };

/** `onChanged` lets the page around the list read again after a version changed state. */
type Props = { caseId: string; label: string; component?: string; only?: number; onChanged?: () => void; source?: VersionSource; initial?: Loaded };
type Asked = { version: Version; transition: Transition };

export function VersionList({ caseId, label, component, only, onChanged, source, initial }: Props) {
  const pathname = usePathname() ?? '/setup/rules';
  const { state, retry, refresh } = useRead(() => (source ? source.load() : loadVersions(caseId, component, only)), initial);
  const { busy, run } = useSetupWrite();
  const [asked, setAsked] = useState<Asked | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  // A press whose answer was lost: nothing is sent again until the list has been read.
  const [unsure, setUnsure] = useState(false);
  const [signedOut, setSignedOut] = useState(false);

  if (signedOut) return <SignedOutState pathname={pathname} />;
  if (state.status === 'loading') return <p className="setup-help">Loading versions…</p>;
  if (state.status === 'error') {
    return (
      <div className="setup-versions">
        <p className="setup-help setup-help--error">We couldn’t load the versions.</p>
        <Button kind="secondary" size="sm" onClick={() => void retry()}>
          Try again
        </Button>
      </div>
    );
  }
  const { caseRevision, items } = state.data;

  const confirm = async () => {
    if (!asked) return;
    const { version, transition } = asked;
    const body = { case_revision: caseRevision, state_id: version.state_id, transition };
    const result = await run(() => (source ? source.review(version.id, body) : reviewVersion(caseId, version.id, body)));
    setAsked(null);
    if (!result) return;
    if (!result.ok) {
      const { error } = result;
      if (error.kind === 'unauthenticated') return setSignedOut(true);
      if (error.kind === 'stale') {
        setNotice({ tone: 'warning', text: CHANGED });
        await refresh();
        return;
      }
      if (isUncertain(error)) setUnsure(true);
      setNotice(failureNotice(error));
      return;
    }
    const fresh = await refresh();
    if (fresh instanceof ApiError) {
      setUnsure(true);
      setNotice({ tone: 'warning', text: 'Sent. We couldn’t reload the versions. Check again before pressing anything else.' });
      return;
    }
    onChanged?.();
    const now = fresh.items.find((v) => v.id === version.id);
    setNotice({ tone: 'success', text: now ? `Version ${now.version} of ${label} is now ${stateWord(now.state).toLowerCase()}.` : `Sent. Version ${version.version} of ${label} is not listed any more.` });
  };

  const checkAgain = async () => {
    if (!(await refresh() instanceof ApiError)) {
      setUnsure(false);
      setNotice(null);
    }
  };

  return (
    <div className="setup-versions">
      {notice && <OutcomeNotice notice={notice} />}
      {unsure && (
        <div>
          <p className="setup-help">{LOST}</p>
          <Button kind="secondary" size="sm" onClick={() => void checkAgain()}>
            Check again
          </Button>
        </div>
      )}
      {items.length === 0 ? (
        <p className="setup-help">No versions to show.</p>
      ) : (
        <ul className="setup-versionlist">
          {items.map((version) => (
            <li key={version.id}>
              <span>Version {version.version}</span>
              <Tag tone="neutral">{stateWord(version.state)}</Tag>
              {version.actions.map((transition) => (
                <Button key={transition} kind="secondary" size="sm" disabled={busy || unsure} onClick={() => setAsked({ version, transition })}>
                  {TRANSITION_LABELS[transition]}
                </Button>
              ))}
            </li>
          ))}
        </ul>
      )}
      {asked && (
        <Dialog title={`${TRANSITION_LABELS[asked.transition]}?`} actionLabel={TRANSITION_LABELS[asked.transition]} busy={busy} busyLabel="Sending…" onAction={() => void confirm()} onCancel={() => setAsked(null)}>
          <p>{confirmText(label, asked.version.version, asked.transition)}</p>
        </Dialog>
      )}
    </div>
  );
}

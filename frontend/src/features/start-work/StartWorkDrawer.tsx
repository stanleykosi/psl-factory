'use client';

// CMP-23 drawer: reads `GET /lines` on every opening, then shows the chooser or a line's drawer. The live contract has no
// default line, so every entry (the main button, the chevron, "+ Start") opens the chooser. `prefill` opens a form
// only for a line this person can start here. A start that answers 200 closes the drawer and goes to the new work item.
import { usePathname, useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';

import { Callout, Loading } from '@/components';

import { DrawerFrame } from './DrawerFrame';
import { FinanceReportDrawer } from '@/features/finance/reports/FinanceReportDrawer';
import { today, type Kind } from '@/features/finance/reports/service';
import { isStartable, LineChooser } from './LineChooser';
import { LineDrawer } from './LineForm';
import { lineFormFor, ownLineFor } from './lines';
import type { Line, Project } from './types';
import { fetchProjects, useLines } from './useStartWork';

import './start-work.css';

export type StartEntry = 'default' | 'chooser';

type Step = { kind: 'entry' } | { kind: 'chooser' } | { kind: 'report'; format: Kind; title: string } | { kind: 'line'; line: Line; project?: Project };

export function StartWorkDrawer({ onClose, prefill, caseId, onStarted: started, onConflict }: {
  /** Every entry opens the chooser; kept so callers need not change. */
  entry?: StartEntry;
  onClose: () => void;
  /** The assistant's draft: opens this line's form directly, when it is one this person can start here. */
  prefill?: { line_key: string; intake: Record<string, unknown> };
  /** With `prefill`: the project the form opens on (a project page's own button), found among the projects this line can start on. */
  caseId?: string;
  /** Replaces the default (close and go to the new work item). */
  onStarted?: (workId: string) => void;
  /** Called when a start answers 409 (the record changed), so the caller can read it again. */
  onConflict?: () => void;
}) {
  const router = useRouter();
  const pathname = usePathname() ?? '/';
  const { state, reload } = useLines();
  const [step, setStep] = useState<Step>({ kind: 'entry' });
  // undefined while looking, null when the project is not one this line starts on (the picker then asks).
  const [chosen, setChosen] = useState<Project | null | undefined>(caseId && prefill ? undefined : null);
  const lineKey = prefill?.line_key;
  useEffect(() => {
    if (!caseId || !lineKey) return;
    let live = true;
    void (async () => {
      try {
        let page: number | undefined;
        for (let n = 0; n < 10; n += 1) {
          const found = await fetchProjects(lineKey, '', page);
          const hit = found.items.find((p) => p.case_id === caseId);
          if (hit || !found.next_page) return live && setChosen(hit ?? null);
          page = found.next_page;
        }
        if (live) setChosen(null);
      } catch {
        if (live) setChosen(null);
      }
    })();
    return () => {
      live = false;
    };
  }, [caseId, lineKey]);

  const onStarted = useCallback(
    (workId: string) => {
      if (started) return started(workId);
      onClose();
      router.push(`/work/${encodeURIComponent(workId)}`);
    },
    [onClose, router, started],
  );

  let view: Step = step;
  if (step.kind === 'entry') {
    const data = state.status === 'ready' ? state.data : undefined;
    const direct = prefill ? data?.items.find((l) => l.key === prefill.line_key && isStartable(l)) : undefined;
    if (direct && chosen === undefined) {
      return (
        <DrawerFrame eyebrow="START WORK" title="Start work" onClose={onClose} focusKey="entry-project">
          <Loading>Loading…</Loading>
        </DrawerFrame>
      );
    }
    if (direct) view = { kind: 'line', line: direct, ...(chosen ? { project: chosen } : {}) };
    else if (prefill && data) {
      // The draft names a line this person can't start here: no form.
      return (
        <DrawerFrame eyebrow="START WORK" title="Start work" onClose={onClose} focusKey="not-here">
          <Callout kind="problem">
            <strong>You can’t start this here.</strong>
          </Callout>
        </DrawerFrame>
      );
    } else if (prefill && state.status === 'loading') {
      return (
        <DrawerFrame eyebrow="START WORK" title="Start work" onClose={onClose} focusKey="entry-loading">
          <Loading>Loading…</Loading>
        </DrawerFrame>
      );
    } else view = { kind: 'chooser' };
  }

  // F-142: a refusal's "start this first" link opens that line with the same project chosen.
  const lines = state.status === 'ready' ? state.data.items : [];
  const earlier = {
    canStart: (key: string) => lines.some((l) => l.key === key && isStartable(l)),
    start: (key: string, project: Project | null) => {
      const line = lines.find((l) => l.key === key);
      if (line) setStep({ kind: 'line', line, ...(project ? { project } : {}) });
    },
  };
  const own = view.kind === 'line' ? ownLineFor(view.line.key) : undefined;
  if (view.kind === 'report') return <FinanceReportDrawer kind={view.format} title={view.title}
    onBack={() => setStep({ kind: 'chooser' })} onClose={onClose} />;
  if (view.kind === 'line' && own) {
    return <own.Own key={own.key} onBack={() => setStep({ kind: 'chooser' })} onClose={onClose} pathname={pathname} />;
  }
  const form = view.kind === 'line' ? lineFormFor(view.line.key) : undefined;
  if (view.kind === 'line' && form) {
    return (
      <LineDrawer
        key={view.line.key}
        form={form}
        line={view.line}
        lineKey={view.line.key}
        onBack={() => setStep({ kind: 'chooser' })}
        onClose={onClose}
        onStarted={onStarted}
        pathname={pathname}
        onConflict={onConflict}
        initialProject={view.project ?? null}
        earlier={earlier}
      />
    );
  }
  return (
    <LineChooser
      state={state}
      onRetry={() => void reload()}
      onNext={(line) => setStep({ kind: 'line', line })}
      onReport={(format,title) => {
        if (format==='payments' || format==='activity' || format==='close') {
          onClose();
          router.push(format==='payments' ? '/finance/payments' : format==='activity' ? '/finance/reports?activity=1#activity' : '/finance/month-end?period='+today().slice(0,7));
        } else setStep({ kind: 'report',format,title });
      }}
      onClose={onClose}
      pathname={pathname}
    />
  );
}

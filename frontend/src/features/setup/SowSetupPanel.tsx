'use client';

// 5 Dec 2026: PSL's Scope of Work layout on the Templates tab (GET /setup/{case_id}/organisation). The organisation's office address is
// permanent, so it is shown here and never typed; it is printed under "Prepared by" on every SOW. PSL's SOW template (version 1 of
// PSL's layout) loads on the organisation's home workspace and every project of the organisation has it. Every value and who may
// load it come from the read.
import { useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, Callout, useToast } from '@/components';

import { useRead } from './read';

function readOrganisation(caseId: string) {
  return call(liveApi.GET('/api/v1/setup/{case_id}/organisation', { params: { path: { case_id: caseId } } }));
}

export function SowSetupPanel({ caseId }: { caseId: string }) {
  const toast = useToast();
  const { state, refresh } = useRead(() => readOrganisation(caseId));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const read = state.status === 'ready' ? state.data : null;
  if (!read) return null;

  const load = async () => {
    setBusy(true);
    setProblem(null);
    try {
      await call(
        liveApi.POST('/api/v1/setup/{case_id}/organisation', {
          params: { path: { case_id: caseId }, header: csrfHeader.header },
          body: { action: 'load_template' },
        }),
      );
      toast.show('PSL’s SOW template is loaded for every project.');
      await refresh();
    } catch (error) {
      setProblem((error instanceof ApiError ? error : networkError()).message || 'Nothing was changed. Try again in a moment.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="setup-page" aria-label="Scope of Work layout">
      <h2 className="wr-head">Scope of Work (PSL layout)</h2>
      {read.office_address === null ? (
        <Callout kind="warning">The organisation’s office address is not recorded yet; every SOW needs it. Ask the administrator to record it.</Callout>
      ) : (
        <p className="setup-meta">Office address printed on every SOW: {read.office_address}</p>
      )}
      {read.can_load_template && !read.template_loaded && (
        <Button kind="secondary" busy={busy} busyLabel="Loading…" disabled={busy} onClick={() => void load()}>
          Load PSL’s SOW template
        </Button>
      )}
      <p className="setup-meta">{read.template_loaded ? `Loaded for every project: ${read.template_label}` : read.template_label}</p>
      {problem && <Callout kind="problem">{problem}</Callout>}
    </section>
  );
}

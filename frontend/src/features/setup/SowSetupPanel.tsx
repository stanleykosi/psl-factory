'use client';

// 5 Dec 2026: Setup for PSL's Scope of Work layout on the Templates tab (GET /setup/{case_id}/organisation). The
// organisation's office address is printed under "Prepared by" on every SOW; it is set on the organisation's home workspace.
// PSL's SOW template (version 1 of PSL's layout) loads on a workspace that does not have it yet. Every value and who may
// change it come from the read.
import { useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { Button, Callout, TextField, useToast } from '@/components';

import { useRead } from './read';

function readOrganisation(caseId: string) {
  return call(liveApi.GET('/api/v1/setup/{case_id}/organisation', { params: { path: { case_id: caseId } } }));
}

export function SowSetupPanel({ caseId }: { caseId: string }) {
  const toast = useToast();
  const { state, refresh } = useRead(() => readOrganisation(caseId));
  const [typed, setTyped] = useState<string | null>(null);
  const [busy, setBusy] = useState<'address' | 'template' | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const read = state.status === 'ready' ? state.data : null;
  if (!read || (!read.can_change && !read.can_load_template && read.office_address !== null)) return null;
  const address = typed ?? read.office_address ?? '';

  const write = async (kind: 'address' | 'template') => {
    setBusy(kind);
    setProblem(null);
    try {
      await call(
        liveApi.POST('/api/v1/setup/{case_id}/organisation', {
          params: { path: { case_id: caseId }, header: csrfHeader.header },
          body: kind === 'address' ? { action: 'office_address', office_address: address.trim() } : { action: 'load_template' },
        }),
      );
      toast.show(kind === 'address' ? 'Office address saved. New SOWs print it.' : 'PSL’s SOW template is loaded on this workspace.');
      setTyped(null);
      await refresh();
    } catch (error) {
      setProblem((error instanceof ApiError ? error : networkError()).message || 'Nothing was changed. Try again in a moment.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="setup-page" aria-label="Scope of Work layout">
      <h2 className="wr-head">Scope of Work (PSL layout)</h2>
      {read.office_address === null && !read.can_change && (
        <Callout kind="warning">No office address is set for the organisation. Ask the organisation admin to add it on the home workspace; every SOW needs it.</Callout>
      )}
      {read.can_change && (
        <>
          <TextField label="Office address (printed on every SOW)" value={address} maxLength={300} onChange={(e) => setTyped(e.target.value)} />
          <Button
            kind="secondary"
            busy={busy === 'address'}
            busyLabel="Saving…"
            disabled={busy !== null || !address.trim() || address.trim() === read.office_address}
            onClick={() => void write('address')}
          >
            Save office address
          </Button>
        </>
      )}
      {read.can_load_template && !read.template_loaded && (
        <Button kind="secondary" busy={busy === 'template'} busyLabel="Loading…" disabled={busy !== null} onClick={() => void write('template')}>
          Load PSL’s SOW template
        </Button>
      )}
      <p className="setup-meta">{read.template_loaded ? `Loaded: ${read.template_label}` : read.template_label}</p>
      {problem && <Callout kind="problem">{problem}</Callout>}
    </section>
  );
}

'use client';

import { useEffect, useRef, useState } from 'react';
import { Button, Table } from '@/components';
import { mappedAccounts } from './service';
import { mappingReview, type MappingReview } from '../mappingReview';

type Row = { account: string; line: string | null; unit: string | null };
type Preview = MappingReview & { rows: Row[]; total: number };

/** Parent keys the review by the full decision context. Discard every page on replacement. */
export function MappingView({ scope, period, mapping, onReviewed }: {
  scope: string; period: string | null; mapping: MappingReview | Preview;
  onReviewed: (review: MappingReview) => void;
}) {
  const [rows, setRows] = useState<Row[]>();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const preview = 'rows' in mapping ? mapping : null;
  const total = preview?.total ?? null;
  async function inspect() {
    const snapshot = mappingReview(mapping);
    if (!snapshot || busy) return;
    const controller = new AbortController();
    request.current = controller;
    setError(false);
    setBusy(true);
    try {
      const accounts = preview && preview.rows.length === total ? preview.rows :
        await mappedAccounts(scope, period, snapshot.mapping_id, total, controller.signal);
      if (controller.signal.aborted) return;
      setRows(accounts);
      onReviewed(snapshot);
    } catch {
      if (!controller.signal.aborted) setError(true);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  if (!mappingReview(mapping)) return <span role="alert">Reload to get a complete account mapping.</span>;
  if (!rows) return <>
    <Button kind="link" busy={busy} busyLabel="Loading accounts…" onClick={() => void inspect()}>
      {total === null ? 'Review the account mapping' : `See the ${total} accounts Chidi mapped`}
    </Button>
    {error && <span role="alert">The full mapping could not be verified. Reload before confirming.</span>}
  </>;
  return <Table caption="The mapping Chidi drafted" rows={rows.map((r, index) => ({ ...r, index }))} rowKey={r => String(r.index)} empty="No accounts were read."
    columns={[
      { key: 'account', header: 'ACCOUNT', cell: r => r.account },
      { key: 'line', header: 'REPORT LINE', cell: r => r.line ?? 'Not mapped. Finance to confirm.' },
      { key: 'unit', header: 'BUSINESS UNIT', cell: r => r.unit ?? 'Not supplied' },
    ]} />;
}

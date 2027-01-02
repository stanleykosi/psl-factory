'use client';

import { useEffect, useRef, useState } from 'react';
import { Button, Table } from '@/components';
import { mappedAccounts, OldServer } from './service';
import { mappingReview, type MappingReview } from '../mappingReview';

type Row = { account: string; line: string | null; unit: string | null };
type Preview = MappingReview & { rows: Row[]; total: number; absent?: { account: string; why: string }[]; absent_total?: number };
const NOT_IN_BOOKS = 'Placed on a report line, but not in this month’s books. It is not counted as zero.';

/** Parent keys the review by the full decision context. Discard every page on replacement. */
export function MappingView({ scope, period, mapping, onReviewed }: {
  scope: string; period: string | null; mapping: MappingReview | Preview;
  onReviewed: (review: MappingReview) => void;
}) {
  const [read, setRead] = useState<{ rows: Row[]; absent: string[] }>();
  const [error, setError] = useState<string>();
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
    setError(undefined);
    setBusy(true);
    try {
      const accounts = preview && preview.rows.length === total ? { rows: preview.rows, absent: preview.absent?.map((a) => a.account) ?? [] } :
        await mappedAccounts(scope, period, snapshot, total, controller.signal);
      if (controller.signal.aborted) return;
      setRead(accounts);
      onReviewed(snapshot);
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof OldServer ? 'Reload to see the account names.' : 'The full mapping could not be verified. Reload before confirming.');
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  if (!mappingReview(mapping)) return <span role="alert">Reload to get a complete account mapping.</span>;
  if (!read) return <>
    <Button kind="link" busy={busy} busyLabel="Loading accounts…" onClick={() => void inspect()}>
      {total === null ? 'Review the account mapping' : `See the ${total} accounts Chidi mapped`}
    </Button>
    {error && <span role="alert">{error}</span>}
  </>;
  // a total above what was listed is said, so nothing is confirmed out of sight without a word
  const more = (preview?.absent_total ?? 0) - (preview?.absent?.length ?? 0);
  return <div>
    <Table caption="The mapping Chidi drafted" rows={read.rows.map((r, index) => ({ ...r, index }))} rowKey={r => String(r.index)} empty="No accounts were read."
      columns={[
        { key: 'account', header: 'ACCOUNT', cell: r => r.account },
        { key: 'line', header: 'REPORT LINE', cell: r => r.line ?? 'Not mapped. Finance to confirm.' },
        { key: 'unit', header: 'BUSINESS UNIT', cell: r => r.unit ?? 'Not set' },
      ]} />
    {read.absent.length > 0 && <Table caption="Accounts not in this month’s books" rows={read.absent.map((account, index) => ({ account, index }))} rowKey={r => String(r.index)} empty=""
      columns={[
        { key: 'account', header: 'NOT IN THE BOOKS', cell: r => r.account },
        { key: 'why', header: 'WHY', cell: () => NOT_IN_BOOKS },
      ]} />}
    {read.absent.length > 0 && more > 0 && <p>{more} more accounts are not in this month’s books.</p>}
  </div>;
}

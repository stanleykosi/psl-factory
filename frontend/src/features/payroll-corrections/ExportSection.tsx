'use client';

// F-109: "HR export awaiting your confirmation" for the named Finance reader: the rows of one HR snapshot, 25 to a page, and
// "Confirm receipt". The rows are text exactly as given (never summed or turned into money). "Receipt recorded" is said only when
// the re-read of the handoff carries a receipt. This route has no key, so a lost answer locks the button.
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, formatDayTime, Skeleton, Table, useToastWhen } from '@/components';

import { receiveCommand, receiveInputs } from './correctionCommands';
import { readHandoff, readRows, sendCommand } from './correctionsApi';
import { asApiErrorOf, completenessWord, NO_ACCESS, rowTable, totalWord, UNCERTAIN_RECEIPT, writeMessage } from './model';
import type { Awaiting, SnapshotRows } from './types';

type Rows = { status: 'loading' } | { status: 'denied' } | { status: 'failed' } | { status: 'ready'; body: SnapshotRows };

export function ExportSection({ caseId, item, replace, onAccessLost }: {
  caseId: string;
  item: Awaiting;
  replace: (workId: number, item: Awaiting | null) => void;
  onAccessLost: (error: ApiError) => void;
}) {
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<Rows>({ status: 'loading' });
  const [sending, setSending] = useState(false);
  const [locked, setLocked] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const busy = useRef(false);
  useToastWhen(done);

  const load = useCallback(() => {
    let current = true;
    readRows(caseId, item.snapshotId, page).then(
      (body) => current && setRows({ status: 'ready', body }),
      (e) => {
        if (!current) return;
        const error = asApiErrorOf(e);
        if (error.kind === 'unauthenticated') onAccessLost(error);
        else setRows({ status: error.kind === 'forbidden' || error.kind === 'not_found' ? 'denied' : 'failed' });
      },
    );
    return () => {
      current = false;
    };
  }, [caseId, item.snapshotId, page, onAccessLost]);

  useEffect(() => load(), [load]);

  const goTo = (n: number) => {
    setRows({ status: 'loading' });
    setPage(n);
  };

  async function confirm() {
    if (busy.current || locked || item.done) return;
    busy.current = true;
    setSending(true);
    setNotice(null);
    setDone(null);
    const ack = { snapshot_id: item.snapshotId, revision: item.revision };
    try {
      await sendCommand(receiveCommand(item.workId, ack), receiveInputs(ack));
      // sent: no second press for this item, whatever the re-read says
      setLocked(true);
      const fresh = await readHandoff(item.workId).catch(() => null);
      if (!fresh) setNotice('Sent. We couldn’t refresh this page. Check it before trying again.');
      else if (fresh.receipt === null) setNotice('Sent. The receipt isn’t showing yet. Check the page before trying again.');
      else {
        replace(item.workId, { ...item, done: true });
        setDone('Receipt recorded');
      }
    } catch (caught) {
      const error = asApiErrorOf(caught);
      if (error.kind === 'unauthenticated') onAccessLost(error);
      else {
        // an answer that may have been lost cannot be repeated (no key on this route)
        if (error.kind === 'network' || (error.kind === 'server' && error.status !== 503)) setLocked(true);
        setNotice(error.kind === 'network' || (error.kind === 'server' && error.status !== 503) ? UNCERTAIN_RECEIPT : writeMessage(error, UNCERTAIN_RECEIPT));
      }
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  const body = rows.status === 'ready' ? rows.body : null;
  const table = body ? rowTable(body) : null;
  return (
    <section className="pcorr-export" aria-labelledby="pcorr-export-title">
      <h2 id="pcorr-export-title" className="pcorr-h2">
        HR export awaiting your confirmation
      </h2>
      {item.done ? (
        <p className="pcorr-result">Receipt recorded</p>
      ) : (
        <p className="pcorr-muted">{item.title}</p>
      )}
      {rows.status === 'loading' && <Skeleton widths={[90, 70, 80]} />}
      {rows.status === 'denied' && <p>{NO_ACCESS}</p>}
      {rows.status === 'failed' && <p role="alert">We couldn’t load the rows. Try again.</p>}
      {body && table && (
        <>
          <dl className="pcorr-facts">
            <div>
              <dt>Snapshot</dt>
              <dd>{body.snapshot_id}</dd>
            </div>
            <div>
              <dt>Entity</dt>
              <dd>
                {body.entity} · {body.period}
              </dd>
            </div>
            <div>
              <dt>As of</dt>
              <dd>{formatDayTime(body.as_of)}</dd>
            </div>
            <div>
              <dt>Completeness</dt>
              <dd>{completenessWord(body.completeness)}</dd>
            </div>
            <div>
              <dt>Total</dt>
              <dd>{totalWord(body.total)}</dd>
            </div>
          </dl>
          <Table
            caption="HR export rows"
            columns={table.columns.map((c, i) => ({ key: c.field, header: c.header, cell: (r: string[]) => r[i] }))}
            rows={table.rows}
            rowKey={(r) => String(table.rows.indexOf(r))}
            empty="This export has no rows."
          />
          <div className="pcorr-pager">
            {page > 1 && (
              <Button kind="secondary" onClick={() => goTo(page - 1)}>
                Previous page
              </Button>
            )}
            {body.next_page !== null && (
              <Button kind="secondary" onClick={() => goTo(body.next_page as number)}>
                Next page
              </Button>
            )}
          </div>
        </>
      )}
      {!item.done && (
        <Button kind="primary" size="lg" disabled={sending || locked} busy={sending} busyLabel="Working…" reason={locked ? 'Check the page before trying again.' : null} onClick={() => void confirm()}>
          Confirm receipt
        </Button>
      )}
      {notice && <Callout kind="problem">{notice}</Callout>}
    </section>
  );
}

'use client';

// 2 Jan 2027: what differs in QuickBooks from the month the Finance Lead approved. The server sends accounts and amounts to the Finance Lead
// only; anyone else gets the count. An amount the read does not give is "Not known", never ₦0.
import { useState } from 'react';

import { Button, formatDate, Table } from '@/components';
import { naira } from '@/features/finance/naira';
import type { Readback } from '@/features/ledger-source/labels';

type Changes = NonNullable<Readback['books_changes']>;
type Account = NonNullable<Changes['accounts']>[number];
type Profit = NonNullable<Changes['profit']>[number];
type Row = { key: string; account: Account; what: string; was: string; now: string; difference: string };

const FIRST = 5;
const NOT_KNOWN = 'Not known';
const NEW = 'Not in the approved reading';
const GONE = 'No longer in QuickBooks’ answer';
const amount = (v: string | null) => naira(v, NOT_KNOWN);
const moved = (v: string | null) => (v === null ? NOT_KNOWN : `${Number(v) > 0 ? '+' : ''}${naira(v, NOT_KNOWN)}`);

export const accountsDiffer = (n: number) => `${n} account${n === 1 ? ' is' : 's are'} different`;

function profitWords(p: Profit, month: string): string {
  const of = p.what === 'month' ? `Profit for ${month}` : 'Profit for the year to date';
  const tail = p.difference === null ? ''
    : Number(p.difference) === 0 ? ', no change'
      : `, ${naira(p.difference.replace(/^-/, ''), NOT_KNOWN)} ${p.difference.startsWith('-') ? 'lower' : 'higher'}`;
  if (p.was === null && p.now === null) return `${of} is not known in either reading.`;
  const said = (v: string | null) => (v === null ? 'not known' : amount(v));
  return `${of}: was ${said(p.was)}, now ${said(p.now)}${tail}.`;
}

function rowsOf(accounts: Account[]): Row[] {
  return accounts.flatMap((account, i) => account.changes.length === 0
    ? [{ key: `${i}`, account, what: account.notes.join('. '), was: '—', now: '—', difference: '—' }]
    : account.changes.map((c, n) => ({
        key: `${i}-${n}`, account, what: c.what,
        was: account.notes.includes(NEW) ? 'Not listed' : amount(c.was),
        now: account.notes.includes(GONE) ? 'Not listed' : amount(c.now),
        difference: moved(c.difference),
      })));
}

export function BooksChanges({ changes, month, title }: { changes: Changes; month: string; title: string }) {
  const [all, setAll] = useState(false);
  const { accounts, profit } = changes;
  return (
    <section className="lg-changes" aria-label={title}>
      <h4 className="lg-changes__head">{title}</h4>
      {!accounts ? (
        <p>{accountsDiffer(changes.count)} from the month approved on {formatDate(changes.approved_at)}. The Finance Lead can see which accounts changed.</p>
      ) : (
        <>
          {profit?.map((p) => <p key={p.what}>{profitWords(p, month)}</p>)}
          <Table<Row>
            caption="Accounts that changed"
            className="lg-changes__table"
            rows={rowsOf(all ? accounts : accounts.slice(0, FIRST))}
            rowKey={(row) => row.key}
            empty="No account is different."
            columns={[
              { key: 'account', header: 'Account', cell: ({ account }) => (
                <span className="lg-changes__account">
                  <strong>{account.name || 'Account with no name'}</strong>
                  <small>{[account.number, account.kind, ...(account.changes.length ? account.notes : [])].filter(Boolean).join(' · ')}</small>
                </span>
              ) },
              { key: 'what', header: 'What changed', cell: (row) => row.what },
              { key: 'was', header: 'Was', num: true, cell: (row) => row.was },
              { key: 'now', header: 'Now', num: true, cell: (row) => row.now },
              { key: 'difference', header: 'Difference', num: true, cell: (row) => row.difference },
            ]}
          />
          {!all && accounts.length > FIRST && (
            <Button kind="text" onClick={() => setAll(true)}>
              Show all {accounts.length} accounts
            </Button>
          )}
        </>
      )}
    </section>
  );
}

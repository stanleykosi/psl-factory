'use client';

// 24 Dec 2026 (P75): what the books showed as owed to and by the company when the forecast starts, not yet in any month. Balances only:
// nothing is placed or added up. "Add to the forecast" fills the add-a-row form; the person chooses the date and saves.
import { Button } from '@/components';

import { ColHead } from '@/features/stations/rows';
import { Foot } from '../line-stations/common';
import type { Readback } from './model';

export type Owed = Readback['st']['in_books'][number];

const SIDE = { in: 'Owed to the company', out: 'Owed by the company' };

export function BooksOwed({ items, amountText, addedNames, full, readOnly, onAdd }: { items: Owed[]; amountText: (v: string) => string; addedNames: string[]; full: boolean; readOnly: boolean; onAdd: (item: Owed) => void }) {
  if (items.length === 0) return null;
  const groups = [
    { key: 'owed', title: 'In the books, not placed yet', note: 'Balances on the day the forecast starts' },
    { key: 'check', title: 'Check whether any of this moves in these months', note: 'Other accounts named receivable or payable' },
  ] as const;
  return (
    <>
      {groups.map((group) => {
        const rows = items.filter((i) => i.group === group.key);
        if (rows.length === 0) return null;
        return (
          <section key={group.key} aria-label={group.title}>
            <ColHead title={group.title} note={group.note} />
            <ul className="fls-books">
              {rows.map((item) => {
                const added = item.added || addedNames.includes(item.account.trim().toLowerCase());
                const why = added ? 'Already added as a row.' : full ? 'A forecast holds up to 50 added rows and 100 rows in total.' : null;
                return (
                  <li key={item.key}>
                    <span className="fls-books__name"><strong>{item.account}</strong>{item.direction && <span className="fls-aside">{SIDE[item.direction]}</span>}{item.note && <span className="fls-aside">{item.note}</span>}</span>
                    <span className="fls-books__amount">{amountText(item.balance)}</span>
                    {!readOnly && item.direction && (
                      <Button kind="secondary" aria-label={`Add ${item.account} to the forecast`} onClick={() => onAdd(item)} disabled={why !== null} reason={why ?? undefined}>
                        Add to the forecast
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      <Foot>These are not in the totals until you add them with the date you expect the money to move.</Foot>
    </>
  );
}

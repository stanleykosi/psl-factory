'use client';

// 24 Dec 2026 (P75): what the books showed as owed to and by the company when the forecast starts, not yet in any month. Balances only:
// nothing is placed or added up. "Add to the forecast" fills the add-a-row form; the person chooses the date and saves.
import { Button } from '@/components';

import { ColHead } from '@/features/stations/rows';
import { Foot } from '../line-stations/common';
import { remainder, type BookPlacement } from './model';

const SIDE = { in: 'Owed to the company', out: 'Owed by the company' };

export function BooksOwed({ items, amountText, full, readOnly, onAdd }: { items: BookPlacement[]; amountText: (v: string) => string; full: boolean; readOnly: boolean; onAdd: (item: BookPlacement) => void }) {
  if (!items.some(item => !item.added || item.draft)) return null;
  const groups = [
    { key: 'draft', title: 'Added to this draft', note: 'Choose the date and save the inputs' },
    { key: 'owed', title: 'In the books, not placed yet', note: 'Balances on the day the forecast starts' },
    { key: 'check', title: 'Check whether any of this moves in these months', note: 'Other accounts named receivable or payable' },
  ] as const;
  return (
    <>
      {groups.map((group) => {
        const rows = items.filter(i => i.draft ? group.key === 'draft' : !i.added && i.group === group.key);
        if (rows.length === 0) return null;
        return (
          <section key={group.key} aria-label={group.title}>
            <ColHead title={group.title} note={group.note} />
            <ul className="fls-books">
              {rows.map((item) => {
                const added = item.draft;
                const left = remainder(item);
                const why = added ? 'Already added as a row.' : item.excess ? 'Correct the excess first.' : !left ? 'No confirmed amount to add.' : full ? 'A forecast holds up to 50 added rows and 100 rows in total.' : null;
                return (
                  <li key={item.key}>
                    <span className="fls-books__name"><strong>{item.account}</strong>{item.direction && <span className="fls-aside">{SIDE[item.direction]}</span>}{item.note && <span className="fls-aside">{item.note}</span>}</span>
                    <span className="fls-books__amount">{amountText(item.balance)}
                      {!item.excess && (left === null || item.remaining !== item.balance) &&
                        <span className="fls-aside">{left === null ? 'Remaining amount unknown' : item.added ? 'Placed in draft' : `${amountText(item.remaining)} remaining`}</span>}
                    </span>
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

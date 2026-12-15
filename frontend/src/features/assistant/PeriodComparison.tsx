'use client';

import { useState } from 'react';
import { Button, Table } from '@/components';
import type { ChatResult } from './types';

type Comparison = NonNullable<ChatResult['comparison']>;

// The server has already matched the basis and currency and calculated the
// signed positions. Never turn a formatted balance (or a blank cell) into a number.
function Measure({ date, amount, position, diverging }: {
  date: string;
  amount: string;
  position: number;
  diverging: boolean;
}) {
  const size = Math.abs(position) / (diverging ? 20 : 10);
  const left = diverging ? 50 - (position < 0 ? size : 0) : 0;
  return (
    <div className="as-measure">
      <span className="as-measure__date">{date}</span>
      <span className={diverging ? 'as-measure__axis as-measure__axis--signed' : 'as-measure__axis'} aria-hidden>
        <span style={{ left: left + '%', width: size + '%' }} />
      </span>
      <span className="as-measure__number">{amount}</span>
    </div>
  );
}

const valid = (n: number) => Number.isInteger(n) && n >= -1000 && n <= 1000;

export function PeriodComparison({ data }: { data: Comparison }) {
  const [table, setTable] = useState(false);
  const rows = data.rows.filter(row => valid(row.current_bar) && valid(row.previous_bar)).slice(0, 5);
  if (!rows.length) return null;
  return (
    <figure className="as-comparison">
      <figcaption>
        <strong>Period comparison</strong>
        <Button size="sm" kind="text" onClick={() => setTable(!table)}>{table ? 'Show bars' : 'Show as table'}</Button>
      </figcaption>
      {table ? (
        <Table
          caption="Comparison values"
          rows={rows.map((row, index) => ({ ...row, key: String(index) }))}
          rowKey={row => row.key}
          empty="No matching amounts in these periods."
          columns={[
            { key: 'measure', header: 'Measure', cell: row => row.label },
            { key: 'current', header: data.current, num: true, cell: row => row.current },
            { key: 'previous', header: data.previous, num: true, cell: row => row.previous },
            { key: 'change', header: 'Change', num: true, cell: row => row.change },
          ]}
        />
      ) : (
        <>
          {rows.map((row, index) => {
            const diverging = row.current_bar < 0 || row.previous_bar < 0;
            return (
              <div className="as-comparison__pair" key={index}>
                <div className="as-comparison__caption">
                  <strong>{row.label}</strong>
                  <span>{row.change === 'Unchanged' ? row.change : 'Change ' + row.change}</span>
                </div>
                <Measure date={data.current} amount={row.current} position={row.current_bar} diverging={diverging} />
                <Measure date={data.previous} amount={row.previous} position={row.previous_bar} diverging={diverging} />
              </div>
            );
          })}
          <p className="as-result__asof">Each pair uses its own scale. Only figures reported for both periods appear here.</p>
        </>
      )}
    </figure>
  );
}

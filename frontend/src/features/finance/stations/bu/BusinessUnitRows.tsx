'use client';

// 15 Dec 2026: PSL Group's business units, as the Setup setting holds them, inside the Business-unit report. A unit connected to a line
// (today SaaS, the PM line) shows what the factory's own invoices and payments say for the month, with Why? naming them; a unit that is
// not connected yet says so and has no figure, never 0. The number of units and the split of shared costs say "PSL to confirm" until set.
import { Tag } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';

import { naira } from '@/features/finance/naira';

import { Money, Plain, PslMark } from '../FinanceStation';
import type { Read } from './model';

type Units = NonNullable<Read['business_units']>;
type Unit = Units['units'][number];
type Doc = { reference: string; amount: string; day: string };

const SHOWN = 8;
const NOT_CONNECTED = 'Not connected yet';

function Docs({ title, rows }: { title: string; rows: Doc[] }) {
  if (rows.length === 0) return <Plain>{title}: none in this month.</Plain>;
  return (
    <Plain>
      {title}: {rows.slice(0, SHOWN).map((d) => `${d.reference} ${naira(d.amount, 'Unknown')} on ${d.day}`).join(' · ')}
      {rows.length > SHOWN ? ` · and ${rows.length - SHOWN} more` : ''}
    </Plain>
  );
}

function why(unit: Unit, period: string) {
  const revenue = unit.revenue;
  if (!revenue) return <Plain>You can’t open the {unit.line_title ?? 'line'} money, so there is no figure to show here.</Plain>;
  return (
    <>
      <Plain>Chidi added up the invoices issued and the payments verified on {unit.line_title} for {period}. They are the same figures as the Overview’s.</Plain>
      {revenue.limited && <Plain>There are too many invoices to add up here, so the invoiced figure is left unknown.</Plain>}
      {!revenue.limited && <Docs title="Invoices" rows={revenue.invoices} />}
      <Docs title="Payments" rows={revenue.payments} />
      {revenue.left_out > 0 && <Plain>{revenue.left_out} invoice{revenue.left_out === 1 ? '' : 's'} you may not read {revenue.left_out === 1 ? 'is' : 'are'} left out.</Plain>}
      {revenue.other_currency > 0 && <Plain>{revenue.other_currency} invoice{revenue.other_currency === 1 ? '' : 's'} in another currency {revenue.other_currency === 1 ? 'is' : 'are'} left out.</Plain>}
    </>
  );
}

/** One row per business unit: the line's invoiced and received figures, or "Not connected yet". */
export function BusinessUnitRevenue({ units }: { units: Units }) {
  return (
    <>
      <ColHead title={`Business units · ${units.period}`} note="From the factory’s own records" />
      {units.units.map((u) => (
        <FieldRow key={u.name} label={u.name} why={u.connected ? why(u, units.period) : <Plain>{u.name} has no line connected to the factory yet, so it has no figure. An administrator connects it in Setup.</Plain>}>
          {u.connected ? (
            <RowText label={u.name}>
              {u.revenue ? (
                <>
                  Invoiced <Money value={u.revenue.invoiced} /> · Received <Money value={u.revenue.received} />
                  {u.staff_cost !== null && <> · Staff cost <Money value={u.staff_cost} /></>}
                </>
              ) : (
                'Not available to you'
              )}
            </RowText>
          ) : (
            <>
              <RowText label={u.name}>{NOT_CONNECTED}</RowText>
              <Tag tone="waiting">{NOT_CONNECTED.toUpperCase()}</Tag>
            </>
          )}
        </FieldRow>
      ))}
    </>
  );
}

/** How many units are set and how shared costs are split: PSL to confirm until each is set. */
export function BusinessUnitCount({ units }: { units: Units }) {
  return (
    <>
      <FieldRow label="Business units" why="PSL Group’s divisions, set in Setup by an administrator.">
        <RowText label="Business units">{units.confirmed ? `${units.count} set · ${units.connected} connected` : 'Not confirmed'}</RowText>
        {!units.confirmed && <PslMark />}
      </FieldRow>
      <FieldRow label="Shared costs split" why="PSL hasn’t set how shared costs are split between units. They stay unsplit, not guessed.">
        <RowText label="Shared costs split">{units.shared_split ?? 'Not set'}</RowText>
        {units.shared_split === null && <PslMark />}
      </FieldRow>
    </>
  );
}

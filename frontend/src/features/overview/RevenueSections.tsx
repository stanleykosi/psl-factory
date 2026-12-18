'use client';

// The Overview's revenue sections (O01 concept E, chosen): period picker, coverage bar, revenue headline and Sources.
// Every figure is a decimal string from GET /overview; an unknown one reads "Not available", never ₦0.
import NextLink from 'next/link';
import { useRouter } from 'next/navigation';
import { useRef, useState } from 'react';

import { Button, DateRangeField, DateRangePanel, useIsPhone, type DateRange } from '@/components';
import { useOutsidePress } from '@/components/internal';
import { naira, NOT_AVAILABLE } from '@/features/finance/naira';

import {
  asOfText, changeLabel, changeOf, changeTone, connectedSources, dayMonth, isPeriod, leftOut, listNames, nairaShort, niceAxis,
  PERIOD_TABS, previousLabel, rangeText, spread, weekdayDate, type FigureKey, type PeriodKey, type Point, type Revenue, type Source,
} from './revenue';

type Pair = { value: string | null; previous: string | null };

/** Revenue is past data: the custom range never reaches a day after today (18 Dec 2026). */
const FUTURE = 'Revenue can’t be in the future';

/** The inline change: a solid triangle (down for a fall) and the percentage, with the earlier figure on hover. */
function ChangeMark({ figure, name, days, size }: { figure: Pair | undefined; name: FigureKey; days: number; size: number }) {
  const change = changeOf(figure);
  if (!change || change.direction === 'flat') return null;
  const tone = changeTone(change, name);
  return (
    <span className={`ov-change ov-change--${tone}`} title={`Before: ${change.before}`} aria-label={changeLabel(change, days)} style={{ fontSize: size }}>
      {change.percent !== null ? (
        <>
          <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden="true" style={change.direction === 'down' ? { transform: 'rotate(180deg)' } : undefined}>
            <path d="M7 2.2 12.6 11.4H1.4z" fill="currentColor" />
          </svg>
          {change.percent}%
        </>
      ) : (
        'New'
      )}
    </span>
  );
}

const figureText = (v: string | null | undefined) => (v === null || v === undefined ? <span className="ov-na">{NOT_AVAILABLE}</span> : naira(v));

/** The period tabs are links, so the chosen period is in the address and can be shared. Custom opens the range picker. */
export function PeriodPicker({ period, from, to }: { period: PeriodKey; from?: string; to?: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLDivElement>(null);
  const tabRef = useRef<HTMLButtonElement>(null);
  const range = { from: from ?? '', to: to ?? '' };
  useOutsidePress([anchorRef], open, () => setOpen(false));
  const show = ({ from: first, to: last }: DateRange) => {
    setOpen(false);
    router.push(first && last ? `/overview?period=custom&from=${first}&to=${last}` : '/overview?period=30d');
  };
  return (
    <div ref={anchorRef} className="ov-period cmp-anchor">
      <div role="tablist" aria-label="Period" className="ov-tabs">
        {PERIOD_TABS.map((tab) =>
          tab.key === 'custom' ? (
            <Button key={tab.key} ref={tabRef} kind="bare" role="tab" aria-selected={period === 'custom'} aria-haspopup="dialog" aria-expanded={open} className="ov-tab" onClick={() => setOpen((o) => !o)}>
              {tab.label}
            </Button>
          ) : (
            <NextLink key={tab.key} href={`/overview?period=${tab.key}`} role="tab" aria-selected={tab.key === period} className="ov-tab" prefetch={false} scroll={false}>
              {tab.label}
            </NextLink>
          ),
        )}
      </div>
      {period === 'custom' && <DateRangeField hideLabel label="Custom dates" value={range} onChange={show} fieldClassName="ov-custom" past={FUTURE} />}
      {open && (
        <DateRangePanel
          end
          past={FUTURE}
          value={range}
          onApply={show}
          onClear={() => show({ from: '', to: '' })}
          onClose={() => {
            setOpen(false);
            tabRef.current?.focus();
          }}
        />
      )}
    </div>
  );
}

export const periodOf = (value: string | null): PeriodKey => (isPeriod(value) ? value : '30d');

export function CoverageBar({ revenue, phone }: { revenue: Revenue; phone: boolean }) {
  const { period, coverage } = revenue;
  const out = leftOut(revenue).map((s) => s.title);
  const connected = connectedSources(revenue).map((s) => s.title);
  const sentence = out.length
    ? `Covers ${listNames(connected)} only. ${listNames(out)} ${out.length > 1 ? 'are' : 'is'} not connected yet, so ${out.length > 1 ? 'they are' : 'it is'} left out, not counted as ₦0.`
    : 'Every revenue source is connected.';
  const asOf = asOfText(revenue.as_of, true);
  return (
    <div className="ov-coverage">
      <strong>{rangeText(period.from, period.to)}</strong>
      {!phone && <span className="ov-muted">As of {asOf}</span>}
      <span className="ov-pill ov-pill--amber">
        {coverage.connected} of {coverage.total} sources connected
      </span>
      <span className="ov-muted">
        {phone ? `As of ${asOfText(revenue.as_of)}. ` : ''}
        {sentence}
        {coverage.other_currency_left_out > 0 && ` ${coverage.other_currency_left_out} invoice${coverage.other_currency_left_out === 1 ? '' : 's'} in another currency ${coverage.other_currency_left_out === 1 ? 'is' : 'are'} left out.`}
      </span>
    </div>
  );
}

const Head = ({ title, note, aside }: { title: string; note?: string; aside?: string }) => (
  <div className="ov-head">
    <span className="ov-head__title">
      <strong>{title}</strong>
      {note && <span>{note}</span>}
    </span>
    {aside && <span className="ov-head__aside">{aside}</span>}
  </div>
);
export { Head as SectionHead };

type Geometry = { w: number; h: number; x0: number; x1: number; top: number; bottom: number };
const DESKTOP: Geometry = { w: 1344, h: 300, x0: 52, x1: 1174, top: 16, bottom: 270 };
const PHONE: Geometry = { w: 346, h: 260, x0: 44, x1: 324, top: 16, bottom: 232 };

/** Running total of Received and Invoiced, the still-owed gap, and the previous period's Received (dashed), with direct labels. */
function Chart({ revenue, phone }: { revenue: Revenue; phone: boolean }) {
  const g = phone ? PHONE : DESKTOP;
  const { series, period, totals } = revenue;
  const days = series.length;
  const values = (pick: (p: Point) => string | null) => [0, ...series.map((p) => (pick(p) === null ? NaN : Number(pick(p))))];
  const received = values((p) => p.received);
  const invoiced = series.every((p) => p.invoiced !== null) ? values((p) => p.invoiced) : null;
  const previous = values((p) => p.previous_received);
  const all = [...received, ...(invoiced ?? []), ...previous].filter(Number.isFinite);
  const { step, top } = niceAxis(Math.max(0, ...all));
  const X = (i: number) => g.x0 + (i / days) * (g.x1 - g.x0);
  const Y = (v: number) => g.bottom - (v / top) * (g.bottom - g.top);
  const line = (vs: number[]) => vs.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ');
  const last = days;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const labelAt = Array.from(new Set(phone ? [0, Math.round(days * 0.4), Math.round(days * 0.7), days] : [0, Math.round(days * 0.25), Math.round(days * 0.5), Math.round(days * 0.75), days])).filter((i) => i >= 0 && i <= days);
  const dayAt = (i: number) => (i === 0 ? period.from : series[i - 1].day);
  const endR = received[last];
  const endI = invoiced ? invoiced[last] : null;
  const endP = previous[last];
  const gapWidth = (g.x1 - g.x0) * 0.1;
  const prevName = `Previous ${period.days === 1 ? 'day' : `${period.days} days`}`;
  const items: { key: string; y: number; name: string; amount: string; fill: string }[] = [];
  if (invoiced && endI !== null) items.push({ key: 'invoiced', y: Y(endI), name: 'Invoiced', amount: totals.invoiced.value ?? '', fill: 'var(--ink)' });
  if (invoiced && endI !== null && endI > endR) items.push({ key: 'owed', y: (Y(endI) + Y(endR)) / 2, name: 'Still owed', amount: totals.still_owed.value ?? '', fill: 'var(--waiting-ink)' });
  items.push({ key: 'received', y: Y(endR), name: 'Received', amount: totals.received.value ?? '', fill: 'var(--verified)' });
  items.push({ key: 'previous', y: Y(endP) + (phone ? 20 : 0), name: prevName, amount: totals.received.previous ?? '', fill: 'var(--ink-muted)' });
  const ys = spread(items.map((i) => i.y), phone ? 16 : 36, g.top - 2, g.bottom - 6);
  const label = `Running total of received and invoiced over ${period.days} ${period.days === 1 ? 'day' : 'days'}, as of ${weekdayDate(period.to)}`;
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${g.w} ${g.h}`} className="ov-chart" width="100%">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={g.x0} y1={Y(t)} x2={g.x1} y2={Y(t)} stroke="var(--rule-soft)" strokeWidth="1" />
          <text x={g.x0 - 8} y={Y(t) + 4} textAnchor="end" fontFamily="IBM Plex Mono" fontSize="11" fill="var(--ink-muted)">
            {t === 0 ? '₦0' : nairaShort(t)}
          </text>
        </g>
      ))}
      {labelAt.map((i) => (
        <text key={i} x={X(i)} y={g.h - 8} textAnchor={i === days && days > 0 && phone ? 'end' : 'middle'} fontFamily="IBM Plex Mono" fontSize="11" fill="var(--ink-muted)">
          {dayMonth(dayAt(i))}
        </text>
      ))}
      {invoiced && endI !== null && endI > endR && <rect x={g.x1 - gapWidth} y={Y(endI)} width={gapWidth} height={Y(endR) - Y(endI)} fill="var(--waiting-tint)" opacity="0.6" />}
      <polyline points={line(previous)} fill="none" stroke="var(--ink-subtle)" strokeWidth="2" strokeDasharray="5 4" />
      {invoiced && <polyline points={line(invoiced)} fill="none" stroke="var(--ink)" strokeWidth="2.5" />}
      <polyline points={line(received)} fill="none" stroke="var(--verified)" strokeWidth="4" />
      {invoiced && endI !== null && <circle cx={g.x1} cy={Y(endI)} r="4" fill="var(--ink)" />}
      <circle cx={g.x1} cy={Y(endR)} r="4" fill="var(--verified)" />
      {items.map((it, n) =>
        phone ? (
          it.key === 'owed' ? null : (
            <text key={it.key} x={g.x1 - 8} y={ys[n]} textAnchor="end" fontFamily="IBM Plex Sans" fontSize={it.key === 'previous' ? 12 : 13} fontWeight={it.key === 'previous' ? 400 : 600} fill={it.fill}>
              {it.name} {nairaShort(Number(it.amount))}
            </text>
          )
        ) : (
          <g key={it.key}>
            <text x={g.x1 + 12} y={ys[n] - 2} fontFamily="IBM Plex Sans" fontSize="13" fontWeight="600" fill={it.fill}>
              {it.name}
            </text>
            <text x={g.x1 + 12} y={ys[n] + 14} fontFamily="IBM Plex Mono" fontSize="12" fill={it.fill}>
              {naira(it.amount)}
            </text>
          </g>
        ),
      )}
    </svg>
  );
}

function Tile({ label, name, figure, days, children }: { label: string; name: FigureKey; figure: Pair; days: number; children?: React.ReactNode }) {
  return (
    <div className="ov-tile">
      <span className="ov-label">{label}</span>
      <span className="ov-tile__line">
        <span className="ov-tile__value">{figureText(figure.value)}</span>
        <ChangeMark figure={figure} name={name} days={days} size={14} />
      </span>
      {children}
    </div>
  );
}

export function Headline({ revenue, phone }: { revenue: Revenue; phone: boolean }) {
  const { totals, period, coverage } = revenue;
  const days = period.days;
  const overdue = totals.overdue.value;
  const clients = totals.overdue_clients;
  const known = totals.invoiced.value !== null;
  return (
    <section aria-label="Revenue headline" className="ov-card">
      <Head
        title="Revenue headline"
        note={phone ? 'all connected sources' : 'Received and invoiced over the period'}
        aside={phone ? undefined : `covers ${coverage.connected} of ${coverage.total} sources · as of ${asOfText(revenue.as_of)}`}
      />
      <div className="ov-big">
        <span className="ov-label">RECEIVED</span>
        <span className="ov-big__line">
          <span className="ov-big__value">{figureText(totals.received.value)}</span>
          <ChangeMark figure={totals.received} name="received" days={days} size={phone ? 15 : 16} />
        </span>
        <span className="ov-muted">
          {phone ? `Running total, ${rangeText(period.from, period.to)} · as of ${asOfText(revenue.as_of)}` : `Received: money actually paid, ${rangeText(period.from, period.to)} · running total`}
        </span>
      </div>
      <div className="ov-chartbox">
        <Chart revenue={revenue} phone={phone} />
      </div>
      <div className="ov-tiles">
        <Tile label="INVOICED" name="invoiced" figure={totals.invoiced} days={days}>
          <span className="ov-muted">{totals.invoices_sent === null ? NOT_AVAILABLE : `${totals.invoices_sent} ${totals.invoices_sent === 1 ? 'invoice' : 'invoices'} sent`}</span>
        </Tile>
        <Tile label="STILL OWED" name="still_owed" figure={totals.still_owed} days={days}>
          <span className="ov-tile__tags">
            {overdue === null ? (
              <span className="ov-muted">Overdue: {NOT_AVAILABLE}</span>
            ) : Number(overdue) > 0 ? (
              <>
                <span className="ov-pill ov-pill--red">Overdue{clients === null ? '' : ` · ${clients} ${clients === 1 ? 'client' : 'clients'}`}</span>
                <span className="ov-muted">{naira(overdue)} overdue</span>
              </>
            ) : (
              known && <span className="ov-muted">Nothing overdue</span>
            )}
          </span>
        </Tile>
        <Tile label="SIGNED · PIPELINE" name="signed" figure={totals.signed} days={days}>
          <span className="ov-muted">{totals.contracts_won === null ? NOT_AVAILABLE : `${totals.contracts_won} new ${totals.contracts_won === 1 ? 'contract' : 'contracts'} won`}</span>
        </Tile>
      </div>
      <div className="ov-foot">
        Changes compare with {previousLabel(days)}, {rangeText(period.previous_from, period.previous_to)}. Hover a change to see the earlier figure. Recognised revenue: PSL to confirm.
      </div>
    </section>
  );
}

/** Received each week: the last, still running week is dashed with a hollow end. */
function Weekly({ source, phone }: { source: Source; phone: boolean }) {
  const w = phone ? 116 : 150;
  const vals = source.weekly.map((x) => (x.received === null ? null : Number(x.received)));
  if (vals.length < 2 || vals.some((v) => v === null)) return <span className="ov-muted">{NOT_AVAILABLE}</span>;
  const nums = vals as number[];
  const max = Math.max(...nums, 1);
  const pts = nums.map((v, i) => [4 + (i / (nums.length - 1)) * (w - 8), 32 - (v / max) * 28] as const);
  const partial = source.weekly[source.weekly.length - 1].partial;
  const solid = partial ? pts.slice(0, -1) : pts;
  const tail = pts[pts.length - 1];
  const str = (p: readonly (readonly [number, number])[]) => p.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  return (
    <svg role="img" aria-label={`Received each week: ${nums.map((n) => nairaShort(n)).join(', ')}`} width={phone ? 116 : 130} height="36" viewBox={`0 0 ${w} 36`} style={{ display: 'block', flex: 'none' }}>
      <line x1="4" y1="32" x2={w - 4} y2="32" stroke="var(--rule-soft)" strokeWidth="1" />
      <polyline points={str(solid)} fill="none" stroke="var(--verified)" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
      {partial && <polyline points={str(pts.slice(-2))} fill="none" stroke="var(--verified)" strokeWidth="2.5" strokeDasharray="3 3" />}
      {partial && <circle cx={tail[0]} cy={tail[1]} r="3.5" fill="var(--surface)" stroke="var(--verified)" strokeWidth="2" />}
    </svg>
  );
}

function Money({ figure, name, days, size = 15 }: { figure: Pair; name: FigureKey; days: number; size?: number }) {
  return (
    <span className="ov-cell">
      <span className="ov-mono" style={{ fontSize: size }}>{figureText(figure.value)}</span>
      <ChangeMark figure={figure} name={name} days={days} size={size - 2} />
    </span>
  );
}

function SourceRow({ source, days, phone }: { source: Source; days: number; phone: boolean }) {
  const f = source.figures;
  if (!source.connected || !f) {
    return phone ? (
      <div className="ov-card-row">
        <span className="ov-row__between">
          <strong>{source.title}</strong>
          <span className="ov-pill ov-pill--grey">Not connected yet</span>
        </span>
        <span className="ov-muted">{source.subtitle}. No figures to show, so none are shown. Connect it in Setup.</span>
        <NextLink href={source.setup_href} className="ov-open" prefetch={false}>Setup</NextLink>
      </div>
    ) : (
      <div className="ov-srow ov-srow--off">
        <span className="ov-srow__name">
          <strong>{source.title}</strong>
          <span className="ov-muted">{source.subtitle}</span>
        </span>
        <span className="ov-srow__off">
          <span className="ov-pill ov-pill--grey">Not connected yet</span>
          <span className="ov-muted">No figures yet, so none are shown.</span>
        </span>
        <span className="ov-srow__end">
          <NextLink href={source.setup_href} className="ov-open" prefetch={false}>Setup</NextLink>
        </span>
      </div>
    );
  }
  const overdue = f.overdue.value;
  const detail = [source.subtitle, f.clients === null ? null : `${f.clients} ${f.clients === 1 ? 'client' : 'clients'}`, ...(phone || f.projects === null ? [] : [`${f.projects} ${f.projects === 1 ? 'project' : 'projects'}`])].filter(Boolean).join(' · ');
  const owed = (
    <>
      <Money figure={f.still_owed} name="still_owed" days={days} size={phone ? 13 : 15} />
      {overdue !== null && Number(overdue) > 0 && (
        <span className="ov-cell">
          <span className="ov-pill ov-pill--red">{phone ? `Overdue · ${naira(overdue)}` : 'Overdue'}</span>
          {!phone && <span className="ov-muted">{naira(overdue)}</span>}
        </span>
      )}
    </>
  );
  if (phone) {
    return (
      <NextLink href={source.href ?? '#'} className="ov-card-row ov-card-row--link" prefetch={false}>
        <span className="ov-row__between">
          <strong>{source.title}</strong>
          <span className="ov-open">Open →</span>
        </span>
        <span className="ov-muted">{detail}</span>
        <span className="ov-row__between">
          <span className="ov-stack">
            <span className="ov-mono ov-mono--lead">{figureText(f.received.value)}</span>
            <span className="ov-cell ov-muted">
              received <ChangeMark figure={f.received} name="received" days={days} size={12} />
            </span>
          </span>
          <Weekly source={source} phone />
        </span>
        <span className="ov-cell ov-cell--small">
          Invoiced {figureText(f.invoiced.value)} <ChangeMark figure={f.invoiced} name="invoiced" days={days} size={12} />
        </span>
        <span className="ov-cell ov-cell--small">
          Signed {figureText(f.signed.value)} <ChangeMark figure={f.signed} name="signed" days={days} size={12} />
        </span>
        <span className="ov-cell ov-cell--small">
          Still owed {owed}
        </span>
      </NextLink>
    );
  }
  return (
    <NextLink href={source.href ?? '#'} className="ov-srow ov-srow--link" prefetch={false}>
      <span className="ov-srow__name">
        <strong>{source.title}</strong>
        <span className="ov-muted">{detail}</span>
      </span>
      <Money figure={f.received} name="received" days={days} />
      <Money figure={f.invoiced} name="invoiced" days={days} />
      <span className="ov-stack">{owed}</span>
      <Money figure={f.signed} name="signed" days={days} />
      <Weekly source={source} phone={false} />
      <span className="ov-srow__end ov-open">Open →</span>
    </NextLink>
  );
}

/** One row per revenue source. A new source is one more entry in the response and so one more row here. */
export function Sources({ revenue }: { revenue: Revenue }) {
  const phone = useIsPhone();
  const { coverage, period } = revenue;
  return (
    <section aria-label="Sources" className="ov-card">
      <Head
        title="Sources"
        note={phone ? 'revenue lines' : 'every revenue line PSL earns from'}
        aside={phone ? `${coverage.connected} of ${coverage.total} connected` : `${coverage.connected} of ${coverage.total} connected · as of ${asOfText(revenue.as_of)}`}
      />
      {!phone && (
        <div className="ov-srow ov-srow--head">
          {['SOURCE', 'RECEIVED', 'INVOICED', 'STILL OWED', 'SIGNED', 'RECEIVED EACH WEEK', ''].map((h, i) => (
            <span key={i} className="ov-label">{h}</span>
          ))}
        </div>
      )}
      {revenue.sources.map((s) => (
        <SourceRow key={s.key} source={s} days={period.days} phone={phone} />
      ))}
      <div className="ov-foot ov-foot--plain">Adding a revenue line adds one row here. Nothing else on this page changes. Click a source to see the clients and invoices behind it.</div>
    </section>
  );
}

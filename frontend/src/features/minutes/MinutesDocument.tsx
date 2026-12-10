'use client';

// 10 Dec 2026 (L08 Review station): the minutes as a printed page, the way the Costing line's SOW and the invoice offer "Download PDF". The
// product has no PDF renderer for minutes (the SOW's is its own layout), so the minutes' own sections, as the client will read them, are
// rendered as a page and "Download PDF" opens the browser's print window ("Save as PDF"). The page is hidden on screen and is the only
// thing a print shows.
import { formatDate } from '@/components';

import { sectionName, type Readback } from './minutesModel';

import './minutes.css';

type Document = NonNullable<Readback['document']>;

export function MinutesDocument({ readback, document, label }: { readback: Readback; document: Document; label: string }) {
  const meeting = readback.meeting;
  return (
    <article className="mn-doc" aria-label={label}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="mn-doc__logo" src="/psl-product-studio-logo.png" alt="Product Studio" />
      <h1 className="mn-doc__title">Minutes: {readback.reference}</h1>
      <p className="mn-doc__meta">{meeting ? `${meeting.purpose} · ${formatDate(meeting.held_at)}` : readback.reference}</p>
      {document.preview.map((s) => (
        <section key={s.heading} className="mn-doc__section">
          <h2>{sectionName(s.heading)}</h2>
          <p>{s.text}</p>
        </section>
      ))}
    </article>
  );
}

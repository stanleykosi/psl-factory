'use client';

// 10 Dec 2026 (L09 Review station): the escalation as the client will see it, as a printed page, the way the Costing line's SOW offers
// "Download PDF". The product has no PDF renderer for this note (the SOW's is its own layout), so the note's own sections are rendered as a
// page and "Download PDF" opens the browser's print window ("Save as PDF"). The page is hidden on screen and is the only thing a print shows.
import { formatDate } from '@/components';

import type { Readback } from './escalationModel';

import './escalation.css';

type Message = NonNullable<Readback['communication']>;

export function EscalationDocument({ message, drafted, label }: { message: Message; drafted: string | null; label: string }) {
  return (
    <article className="esc-doc" aria-label={label}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="esc-doc__logo" src="/psl-product-studio-logo.png" alt="Product Studio" />
      <h1 className="esc-doc__title">{message.title}</h1>
      <p className="esc-doc__meta">
        {message.recipients && message.recipients.length > 0 ? `To ${message.recipients.join(', ')}` : 'Recipients not shown'}
        {drafted ? ` · Drafted ${formatDate(drafted)}` : ''}
      </p>
      {message.sections.map((s, i) => (
        <section key={i} className="esc-doc__section">
          <h2>{s.heading}</h2>
          <p>{s.text}</p>
        </section>
      ))}
    </article>
  );
}

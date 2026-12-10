'use client';

// 10 Dec 2026 (L11 Review station): the report as a printed page, the way the Costing line's SOW and the invoice offer "Download PDF". The
// product has no PDF renderer for this report (the SOW's is its own layout), so the report's own sections are rendered as a page and
// "Download PDF" opens the browser's print window ("Save as PDF"). The page is hidden on screen and is the only thing a print shows.
import { formatDate } from '@/components';

import { documentName, periodWords, NOT_RECORDED, type Report, type ReportDocument as Document } from './model';

import './leadership.css';

export function ReportDocument({ title, report, document, label }: { title: string; report: Report; document: Document; label: string }) {
  return (
    <article className="ldr-doc" aria-label={label}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="ldr-doc__logo" src="/psl-product-studio-logo.png" alt="Product Studio" />
      <h1 className="ldr-doc__title">{title}</h1>
      <p className="ldr-doc__meta">
        {periodWords(report.selection)} · Drafted {formatDate(document.drafted_at)}
      </p>
      {document.sections.map((s) => (
        <section key={s.key} className="ldr-doc__section">
          <h2>{documentName(s.key)}</h2>
          <p>{s.text.trim() === '' ? NOT_RECORDED : s.text}</p>
        </section>
      ))}
    </article>
  );
}

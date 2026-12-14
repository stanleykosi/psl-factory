'use client';

import { memo, useEffect, useRef, useState } from 'react';

import { Button, Disclosure, Icon, Link, Tag, TextArea, type TagTone } from '@/components';

import { PeriodComparison } from './PeriodComparison';
import { watWords } from './labels';
import { fileHref, isPaymentStatement, needsInput, workspaceHref } from './model';
import type { ChatResult, Message } from './types';

const displayKind: Record<string, string> = {
  books: 'QuickBooks', reports: 'Finance', lines: 'Work', briefing: 'Your work', assistant: 'Assistant', guidance: 'Advice', processes: 'Processes',
};

function tone(result: ChatResult): TagTone {
  if (result.refresh) return 'agent';
  if (needsInput(result.status)) return 'person';
  if (['Waiting for records', 'On hold', 'Sources changed', 'Waiting for review'].includes(result.status)) return 'waiting';
  if (result.status === 'Verified') return 'done';
  return 'neutral';
}

function Metrics({ values }: { values: ChatResult['metrics'] }) {
  return (
    <dl className="as-result__metrics">
      {values.map((metric, index) => (
        <div key={index}>
          <dt>{metric.label}</dt>
          <dd>{metric.value}</dd>
          {metric.detail && <dd className="as-result__detail">{metric.detail}</dd>}
        </div>
      ))}
    </dl>
  );
}

function filesFor(message: Message) {
  return (message.result?.links ?? []).flatMap((link) => {
    const href = link.download && fileHref(link.url, message.id);
    return href ? [{ label: link.label, href }] : [];
  });
}

export const ResultSummary = memo(function ResultSummary({ message, monitoring = true }: { message: Message; monitoring?: boolean }) {
  const result = message.result;
  if (!result) return null;
  const files = filesFor(message);
  if (!result.title && !result.status && !result.metrics.length && !files.length) return null;
  const kind = displayKind[result.kind];
  return (
    <section className={result.metrics.length || files.length ? 'as-result' : 'as-result as-result--compact'} aria-label={result.title || kind || 'Result'}>
      <header className="as-result__head">
        <strong>{result.title || kind}</strong>
        {result.status && <Tag className="as-result__status" tone={tone(result)} pulse={monitoring && result.refresh}>{result.status}</Tag>}
      </header>
      {result.comparison ? <PeriodComparison data={result.comparison} /> :
        !!result.metrics.length && <Metrics values={result.metrics.slice(0, 6)} />}
      {result.metrics.length > 6 && (
        <Disclosure summary={'Show all ' + result.metrics.length + ' figures'} openSummary="Show fewer figures" look="link">
          <Metrics values={result.metrics.slice(6)} />
        </Disclosure>
      )}
      {!!files.length && (
        <div className="as-result__links">
          {files.map(({ label, href }) => <Download key={href} url={href} label={label} />)}
          <Copy message={message} />
        </div>
      )}
      {result.as_of && <p className="as-result__asof">{kind && !result.title.includes(kind) ? kind + ' · ' : ''}As of {watWords(result.as_of)}</p>}
    </section>
  );
});

function copyText(message: Message) {
  const result = message.result;
  return [
    result && [result.title, result.status, result.as_of && watWords(result.as_of)].filter(Boolean).join(' · '),
    ...(result?.comparison ? [
      ['Measure', result.comparison.current, result.comparison.previous, 'Change'].join('\t'),
      ...result.comparison.rows.map(row => [row.label, row.current, row.previous, row.change].join('\t')),
    ] : []),
    ...(result?.metrics ?? []).map((m) => [m.label, m.value, m.detail].filter(Boolean).join(' — ')),
    message.answer,
    message.sources.length ? 'Sources\n' + message.sources.map((source) => '• ' + source.label).join('\n') : '',
  ].filter(Boolean).join('\n\n');
}

function Copy({ message }: { message: Message }) {
  const [state, setState] = useState<'ready' | 'copied' | 'manual'>('ready');
  useEffect(() => {
    if (state !== 'copied') return;
    const timeout = setTimeout(() => setState('ready'), 2500);
    return () => clearTimeout(timeout);
  }, [state]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(copyText(message));
      setState('copied');
    } catch { setState('manual'); }
  }
  const report = message.result?.kind === 'reports' && filesFor(message).length > 0;
  const label = report ? (message.result?.status === 'Checklist only' ? 'Copy checklist' : 'Copy report') : 'Copy answer';
  return (
    <>
      <Button kind="bare" className="as-copy" title="Copy the answer, figures and sources" onClick={() => void copy()}>
        {state === 'copied' ? <Icon name="check" /> : (
          <svg aria-hidden="true" width="16" height="16" viewBox="0 0 18 18" stroke="currentColor" fill="none" strokeWidth="1.6" focusable="false">
            <path d="M5 5h10v11H5zM2 13V2h10" />
          </svg>
        )}
        <span aria-live="polite">{state === 'copied' ? 'Copied' : label}</span>
      </Button>
      {state === 'manual' && (
        <div className="as-copy__manual">
          <TextArea label="Choose the text and copy it on your device" value={copyText(message)} readOnly onFocus={(event) => event.currentTarget.select()} />
          <Button kind="text" size="sm" onClick={() => setState('ready')}>Close</Button>
        </div>
      )}
    </>
  );
}

// Keep errors in the conversation. The endpoint checks current authority and
// the requested edition. Never save an expired session page as a workbook.
async function downloadFile(url: string) {
  const response = await fetch(new Request(new URL(url, window.location.origin), { credentials: 'same-origin', cache: 'no-store', redirect: 'error' }));
  const type = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase();
  const extension = isPaymentStatement(url) || url.endsWith('/invoice.pdf') ? 'pdf' : url.includes('/weekly-report/deck/') ? 'pptx' : 'xlsx';
  const permitted = {
    xlsx: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
    pptx: ['application/vnd.openxmlformats-officedocument.presentationml.presentation'],
    // The protected bank evidence endpoint serves the original PDF as binary.
    pdf: ['application/pdf', 'application/octet-stream'],
  };
  if (!response.ok || !type || !permitted[extension].includes(type)) throw new Error('Download unavailable');
  const blob = await response.blob();
  const header = new Uint8Array(await blob.slice(0, 5).arrayBuffer());
  const signature = extension === 'pdf' ? [37, 80, 68, 70, 45] : [80, 75, 3, 4];
  if (!signature.every((byte, index) => header[index] === byte)) throw new Error('Unexpected file format');
  const filename = /filename="?([^";]+)"?/i.exec(response.headers.get('Content-Disposition') ?? '')?.[1];
  const safeName = filename?.replace(/[^a-z0-9_. -]/gi, '_');
  const href = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = href;
  const fallback = url.endsWith('/invoice.pdf') ? 'PSL-invoice.pdf' : extension === 'pdf' ? 'PSL-payment-statement.pdf' : 'PSL-report.' + extension;
  anchor.download = safeName?.toLowerCase().endsWith('.' + extension) ? safeName : fallback;
  document.body.appendChild(anchor);
  try { anchor.click(); }
  finally {
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
  }
}

function Download({ url, label }: { url: string; label: string }) {
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<'started' | 'failed'>();
  useEffect(() => {
    if (outcome !== 'started') return;
    const timer = setTimeout(() => setOutcome(undefined), 3000);
    return () => clearTimeout(timer);
  }, [outcome]);
  const downloading = useRef(false);
  async function start() {
    if (downloading.current) return;
    downloading.current = true;
    setOutcome(undefined);
    setBusy(true);
    try { await downloadFile(url); setOutcome('started'); }
    catch { setOutcome('failed'); }
    finally { setBusy(false); downloading.current = false; }
  }
  return (
    <>
      <Button icon="down" size="sm" busy={busy} busyLabel="Downloading…" onClick={() => void start()}>{label}</Button>
      {outcome === 'started' && <span className="as-downloaded" role="status">Download started</span>}
      {outcome === 'failed' && <span className="psl-error" role="alert">I couldn’t download this version. Check your access or ask for the latest copy.</span>}
    </>
  );
}

export const AnswerTools = memo(function AnswerTools({ message }: { message: Message }) {
  const links = (message.result?.links ?? []).flatMap((link) => {
    const href = !link.download && workspaceHref(link.url);
    return href ? [{ label: link.label, href }] : [];
  });
  return (
    <>
      {!!links.length && (
        <div className="as-result__links">
          {links.map(({ href, label }, index) => (
            <Link key={index} href={href} prefetch={false}>{label} <Icon name="chev-r" /></Link>
          ))}
        </div>
      )}
      {!filesFor(message).length && (
        <div className="as-tools">
          <Copy message={message} />
          {message.finished_at && !message.result?.as_of && <span>Answered {watWords(message.finished_at)}</span>}
        </div>
      )}
    </>
  );
});

'use client';

import { useEffect, useId, useRef, useState } from 'react';

import { Button, SourceTag } from '@/components';
import { UUID } from '@/shell/staffHref';

import { fetchEvidence, type EvidenceTarget } from './api';
import { workspaceHref } from './model';
import type { Conversation, Message } from './types';

type Source = Message['sources'][number];
type Readback = Awaited<ReturnType<typeof fetchEvidence>>;
type State = { state: 'reading' | 'unavailable' } | { state: 'ready'; content: Readback };

// A citation may refer to a bid shared *into* the reader's project. Never
// infer an origin, or fetch a free-form URL from a message or source label.
function targetFor(url: string, chat: Conversation): EvidenceTarget | undefined {
  const path = /^\/api\/v1\/projects\/([^/]+)\/assistant\/(.+)$/.exec(url);
  if (!path || !UUID.test(path[1]) || (chat.scope !== 'department' && chat.case_id !== path[1])) return;
  const [, case_id, segment] = path;
  const report = /^business-unit-reports\/([1-9]\d*)$/.exec(segment);
  if (chat.agent === 'chidi' && report && Number.isSafeInteger(Number(report[1]))) {
    return { case_id, report_id: Number(report[1]) };
  }
  const bid = /^shared-bids\/([1-9]\d*)\/releases\/([1-9]\d*)$/.exec(segment);
  if (chat.agent === 'tola' && bid && Number.isSafeInteger(Number(bid[1])) && Number.isSafeInteger(Number(bid[2]))) {
    return { case_id, bid_id: Number(bid[1]), sharing_id: Number(bid[2]) };
  }
}

export function SourceEvidence({ source, chat }: { source: Source; chat: Conversation }) {
  const target = targetFor(source.django_url, chat);
  if (!target) return <SourceTag prefetch={false} label={source.label} href={workspaceHref(source.django_url)} />;
  return <PrivateEvidence label={source.label} target={target} />;
}

function PrivateEvidence({ label, target }: { label: string; target: EvidenceTarget }) {
  const panelId = useId();
  const [result, setResult] = useState<State>();
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => { pending.current?.abort(); }, []);

  async function toggle() {
    if (result) {
      pending.current?.abort();
      pending.current = null;
      setResult(undefined);
      return;
    }
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setResult({ state: 'reading' });
    try {
      const content = await fetchEvidence(target, controller.signal);
      if (controller.signal.aborted) return;
      if (typeof content?.title !== 'string' || typeof content.scope !== 'string'
        || !Array.isArray(content.entries)
        || !content.entries.every((item) => typeof item?.label === 'string' && typeof item.value === 'string')) {
        setResult({ state: 'unavailable' });
      } else {
        setResult({ state: 'ready', content });
      }
    } catch {
      if (!controller.signal.aborted) setResult({ state: 'unavailable' });
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  return (
    <div className="as-citation">
      <Button kind="secondary" size="sm" aria-expanded={!!result} aria-controls={result ? panelId : undefined} onClick={() => void toggle()}>
        {result ? 'Close source' : 'View source'} · {label}
      </Button>
      {result && (
        <section id={panelId} aria-label={label} className="as-citation__record">
          {result.state === 'reading' && <span role="status">Checking access and opening the source…</span>}
          {result.state === 'unavailable' && <span role="alert">I couldn’t open this source. It may have changed or no longer be shared with you.</span>}
          {result.state === 'ready' && (
            <>
              <strong>{result.content.title}</strong>
              <p className="psl-hint">{result.content.scope}</p>
              {result.content.entries.length ? (
                <dl>
                  {result.content.entries.map(({ label: name, value }, index) => (
                    <div key={index}><dt>{name}</dt><dd>{value || 'Unknown'}</dd></div>
                  ))}
                </dl>
              ) : <p>{'bid_id' in target ? 'There’s no readable text in this release.' : 'No figures were provided.'}</p>}
            </>
          )}
        </section>
      )}
    </div>
  );
}

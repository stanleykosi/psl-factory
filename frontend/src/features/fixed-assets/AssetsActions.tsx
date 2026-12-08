'use client';

// F-102: the links the section renderer cannot draw (it links app paths only): the date-proof PDFs and the accounting note. A proof
// link is drawn only for a fact id the read lists; the PDF is served only to a person with access. The accounting note link is the
// returned URL as sent, and nothing at all when it is null.
// F-102B: and the write forms (AssetsForms.tsx). Which form is drawn follows the read alone (`review_options`, `review_evidence`,
// `opening_return`, the register); the page has no rule about who may act, and a form the read does not offer is absent.
import { useState } from 'react';

import { Callout, Link, Panel, useToastWhen } from '@/components';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { safeHref } from '@/features/work-item/live/model';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';

import type { AssetsReadback } from './assetsAdapter';
import { CaptureFormBlock, DatesFormBlock, OpeningFormBlock, ReviewFormBlock } from './AssetsForms';
import { IDS, reviewForms, TEXT } from './assetsModel';
import { proofLinks } from './labels';

export function AssetsActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<AssetsReadback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const [last, setLast] = useState<string | null>(null);
  const [lastForm, setLastForm] = useState<string | null>(null);
  useToastWhen(send.notice?.kind === 'success' ? TEXT.recorded : null);
  if (readback.error) {
    return readback.error.signIn ? (
      <p>
        <Link href={`/sign-in?next=${encodeURIComponent(`/work/${ctx.workId}`)}`}>Sign in</Link>
      </p>
    ) : null;
  }
  const a = readback.assets;
  const proofs = proofLinks(a);
  const note = safeHref(typeof a.accounting_note_url === 'string' ? a.accounting_note_url : null);
  const byId = (id: string) => commands.find((c) => c.id === id);
  const tracked: typeof send = { ...send, run: (command, inputs) => (setLast(command.id), send.run(command, inputs)) };
  // an error shows under the form that was pressed last
  const noticeFor = (id: string) =>
    last === id && send.notice?.kind === 'error' ? (
      <Callout kind="problem">
        {send.notice.text}
        {send.notice.detail && <> {send.notice.detail}</>}
      </Callout>
    ) : null;
  const review = byId(IDS.review);
  const capture = byId(IDS.capture);
  const dates = byId(IDS.dates);
  const opening = byId(IDS.opening);
  const forms = review ? reviewForms(a) : [];
  const evidence = a.review_evidence ?? [];
  return (
    <>
      {(proofs.length > 0 || note !== null) && (
        <Panel kind="readonly" head="Proof and notes" headingLevel={2}>
          {proofs.length > 0 && (
            <ul>
              {proofs.map((p) => (
                <li key={p.factId}>
                  <a className="psl-link" href={`/api/v1/work/${ctx.workId}/assets/date-proofs/${p.factId}`} target="_blank" rel="noopener noreferrer">
                    Open proof
                  </a>{' '}
                  <span className="ws-detail">{p.assetId ? `Date proof for ${p.assetId}` : `Other proof ${p.factId}`}</span>
                </li>
              ))}
            </ul>
          )}
          {note !== null && (
            <p>
              <a className="psl-link" href={note} target="_blank" rel="noopener noreferrer">
                Open accounting note
              </a>
            </p>
          )}
        </Panel>
      )}
      {(forms.length > 0 || capture || dates || opening) && (
        <div className="wr-actions">
          {review && forms.map((f) => <ReviewFormBlock key={f.key} form={f} send={tracked} command={review} evidence={evidence} onPress={() => setLastForm(f.key)} notice={lastForm === f.key ? noticeFor(IDS.review) : null} />)}
          {capture && <CaptureFormBlock send={tracked} command={capture} evidence={evidence} notice={noticeFor(IDS.capture)} />}
          {dates && <DatesFormBlock assets={a} send={tracked} command={dates} evidence={evidence} notice={noticeFor(IDS.dates)} />}
          {opening && <OpeningFormBlock send={tracked} command={opening} notice={noticeFor(IDS.opening)} />}
        </div>
      )}
    </>
  );
}

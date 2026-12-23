'use client';

// SCR-09 (/projects/<case_id>/payroll/<request_id>): one payroll request: its provider files with what the API says of each, the
// upload, the file error board, the rows that need HR, and "Continue to matching". Every control follows what the API served; the page
// decides no access. A write is sent once per press; success is said from the re-read.
import { useRouter } from 'next/navigation';
import { useCallback, useState } from 'react';

import { ApiError } from '@/api/errors';
import type { PayrollInput, PayrollInputs, PayrollStartChoices } from '@/api/types';
import { Callout, Panel, Tag, useToastWhen, When } from '@/components';

import { downloadTemplate, readInputs, readStartChoices, startRun, uploadInput } from './api';
import { InputRows } from './InputRows';
import { useLoad, usePayrollWrites, asError } from './hooks';
import { inputViews, newestAccepted, parseId, startBody, TEXT } from './model';
import { PayrollFrame, PartNote } from './PayrollFrame';
import { StartPanel } from './StartPanel';
import { TemplateButtons, UploadForm, type Board } from './UploadForm';

export function RequestPage({ caseId, requestSegment }: { caseId: string; requestSegment: string }) {
  const requestId = parseId(requestSegment);
  const router = useRouter();
  const read = useCallback(() => (requestId === null ? Promise.reject(new ApiError(404, 'not_found', 'not_found', TEXT.notFound)) : readInputs(caseId, requestId)), [caseId, requestId]);
  const { state, reload, signedOut, denyWrite } = useLoad<PayrollInputs>(read);
  const readChoices = useCallback(() => (requestId === null ? Promise.reject(new ApiError(404, 'not_found', 'not_found', TEXT.notFound)) : readStartChoices(caseId, requestId)), [caseId, requestId]);
  const choices = useLoad<PayrollStartChoices>(readChoices);
  const [ready, setReady] = useState<Record<number, number>>({});
  const onReady = useCallback((id: number, n: number) => setReady((now) => (now[id] === n ? now : { ...now, [id]: n })), []);
  const reloadAll = useCallback(async () => {
    const [fresh] = await Promise.all([reload(), choices.reload()]);
    return fresh;
  }, [reload, choices]);
  const writes = usePayrollWrites(`${caseId}:${requestId}`, reloadAll, denyWrite);
  const [board, setBoard] = useState<Board | null>(null);
  const [downloadFailed, setDownloadFailed] = useState<string | null>(null);
  useToastWhen(writes.notice?.kind === 'success' ? writes.notice.text : null);

  const data = state.status === 'ready' ? state.data : null;
  const views = data ? inputViews(data.inputs) : [];
  const newest = data ? newestAccepted(data.inputs.filter((i) => i.accepted), data.request.providers) : {};

  async function download(provider: string, format: 'json' | 'csv' | 'xlsx') {
    if (requestId === null) return;
    setDownloadFailed(null);
    try {
      await downloadTemplate(caseId, requestId, provider, format);
    } catch (error) {
      const e = asError(error);
      setDownloadFailed(e.kind === 'forbidden' ? TEXT.restricted : e.kind === 'not_found' ? TEXT.notFound : 'We couldn’t download the template. Try again.');
    }
  }

  async function send(make: (key: string) => FormData) {
    if (!data || requestId === null) return { outcome: 'skipped' as const };
    const { outcome, result } = await writes.run(
      'upload',
      (key) => uploadInput(caseId, requestId, make(key)),
      (made, fresh) => {
        const found = (fresh as PayrollInputs).inputs.some((i) => i.id === made.input.id);
        // a refused file is not in the list: the board says so; an accepted one must be
        return made.input.accepted ? (found ? 'The file was uploaded.' : null) : 'The file was not imported.';
      },
    );
    return { outcome, input: result?.input as PayrollInput | undefined };
  }

  async function start(inputIds: number[], snapshotId: number | null) {
    if (!choices.state || choices.state.status !== 'ready' || requestId === null) return;
    const c = choices.state.data;
    const { outcome, result } = await writes.run(
      'start',
      (key) => startRun(startBody(caseId, c.case_revision, key, c.request.reference, requestId, inputIds, snapshotId)),
      () => 'The payroll run has started.',
    );
    if (outcome === 'sent' && result) router.push(`/work/${result.workId}`);
  }

  return (
    <PayrollFrame caseId={caseId} load={state} signedOut={signedOut || writes.signedOut || choices.signedOut} title={data ? data.request.reference : 'Payroll request'} sub={data ? `${data.request.period} · ${data.request.currency} · ${data.request.providers.join(' and ')}` : undefined} current={data?.request.reference ?? 'Request'}>
      {data && (
        <div className="pr-body">
          <div className="pr-main">
            <Panel head="Provider files" headingLevel={2} bodyClassName="pr-stack">
              {views.length === 0 ? (
                <p className="pr-line">No files have been uploaded yet.</p>
              ) : (
                <ul className="pr-list">
                  {views.map((v) => (
                    <li key={v.id} className="pr-card">
                      <div className="pr-cardhead">
                        <h3 className="pr-title">
                          {v.provider} · version {v.version}
                        </h3>
                        <Tag tone={v.tone}>{v.label}</Tag>
                      </div>
                      <p className="pr-note">
                        Uploaded <When value={v.created} show="daytime" />
                        {v.replaces && ` · ${v.replaces}`}
                      </p>
                      {v.codes.map((c) => (
                        <p key={c.code} className={c.text ? 'pr-line' : 'pr-code'}>
                          {c.text ?? c.code}
                        </p>
                      ))}
                      {newest[v.provider] === v.id && <InputRows caseId={caseId} inputId={v.id} provider={v.provider} onReady={onReady} />}
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel head="Continue to matching" headingLevel={2} bodyClassName="pr-stack">
              {choices.state.status === 'ready' ? (
                <StartPanel choices={choices.state.data} readyById={ready} notice={writes.notice} busy={writes.pending === 'start'} locked={writes.locked.has('start')} onStart={(ids, snap) => void start(ids, snap)} />
              ) : choices.state.status === 'error' ? (
                <PartNote error={choices.state.error} />
              ) : null}
            </Panel>
          </div>
          <div className="pr-aside">
            <Panel head="Upload a file" headingLevel={2} bodyClassName="pr-stack">
              <UploadForm data={data} notice={writes.notice} busy={writes.pending === 'upload'} locked={writes.locked.has('upload')} onSend={send} onTemplate={(p, f) => void download(p, f)} board={board} onBoard={setBoard} />
            </Panel>
            <Panel head="Templates" headingLevel={2} bodyClassName="pr-stack">
              {data.provider_options.map((o) => (
                <div key={o.provider} className="pr-stack">
                  <p className="pr-title">{o.provider}</p>
                  <div className="pr-buttons">
                    <TemplateButtons provider={o.provider} option={o} onTemplate={(p, f) => void download(p, f)} />
                  </div>
                </div>
              ))}
              {downloadFailed && <Callout kind="problem">{downloadFailed}</Callout>}
            </Panel>
          </div>
        </div>
      )}
    </PayrollFrame>
  );
}

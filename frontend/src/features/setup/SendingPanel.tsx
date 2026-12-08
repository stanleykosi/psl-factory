'use client';

// 8 Dec 2026 (design engineer decision, PSL to confirm): Setup, "Sending to the client". Sending the SOW to the client is optional,
// per project. Where the recipients and the storage rule are set up the factory sends the SOW; where they are not, the project's PM
// records when the SOW was sent. This view says which it is, in business words, and who receives it. The two rules are typed, versioned
// policy components (D11.recipient_grant_refs and D11.template_storage_retention_rules) and change only through their own draft,
// validation and activation; nothing is invented here, and no value is shown that the read did not give.
import { call, liveApi } from '@/api/client';
import { Callout, Tag } from '@/components';

import { useRead } from './read';

export function SendingPanel({ caseId }: { caseId: string }) {
  const { state } = useRead(() => call(liveApi.GET('/api/v1/setup/{case_id}/sending', { params: { path: { case_id: caseId } } })));
  const read = state.status === 'ready' ? state.data : null;
  if (!read) return null;
  return (
    <section className="setup-page setup-sending" aria-label="Sending to the client">
      <h2 className="wr-head">Sending to the client</h2>
      <p className="setup-meta">
        <Tag tone={read.set_up ? 'done' : 'neutral'}>{read.set_up ? 'SET UP' : 'NOT SET UP'}</Tag>
      </p>
      <p>{read.summary}</p>
      {read.set_up ? (
        <>
          <p className="setup-meta">{`Sent to: ${read.recipients.join(', ')}`}</p>
          <p className="setup-meta">{read.retention_days === null ? 'How long the sent SOW is kept: not recorded' : `The sent SOW is kept for ${read.retention_days} days.`}</p>
        </>
      ) : (
        <>
          {read.missing.length > 0 && <p className="setup-meta">{`Still to set up: ${read.missing.join('; ')}.`}</p>}
          <Callout kind="info">Sending is optional. Without it, the project’s PM sends the SOW and records who it went to, how and when on the Client signs page.</Callout>
        </>
      )}
      {!read.can_edit && <p className="setup-meta">Setting up the recipients and the storage rule is done by the administrator who activates policy for this project.</p>}
    </section>
  );
}

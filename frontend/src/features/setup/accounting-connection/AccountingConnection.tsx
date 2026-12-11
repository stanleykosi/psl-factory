'use client';

import { useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import { Button } from '@/components';
import { useMe } from '@/shell/AppShell';
import { SetupReadState } from '../ReadStates';
import { useSetupRead } from '../SetupFrame';
import { useRead } from '../read';

const labels = {
  connected: 'Connected', disconnected: 'Disconnected', reconnect_required: 'Reconnect required',
  revocation_pending: 'Reads paused · disconnect awaiting confirmation',
};
const read = () => call(liveApi.GET('/api/v1/setup/accounting-connection'));

function ConnectionPanel() {
  const { state, retry } = useRead(read);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [problem, setProblem] = useState('');
  const result = useSearchParams().get('result');
  useSetupRead(state.status);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={retry} what="the accounting connection" />;
  const data = state.data;

  async function act(disconnect: boolean) {
    if (busy) return;
    setBusy(true);
    setProblem('');
    try {
      const options = { params: csrfHeader, body: {} };
      if (disconnect) {
        await call(liveApi.POST('/api/v1/setup/accounting-connection/disconnect', options));
        setConfirm(false);
      } else {
        const reply = await call(liveApi.POST('/api/v1/setup/accounting-connection/authorize', options));
        window.location.assign(reply.authorize_url);
        return;
      }
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'The connection could not be updated.');
    }
    await retry();
    setBusy(false);
  }
  return <section className="setup-page">
    <h2>QuickBooks Online</h2>
    <p aria-live="polite"><strong>{labels[data.status]}</strong></p>
    {result === 'cancelled' && <p>You cancelled at Intuit.</p>}
    {(result === 'invalid' || result === 'failed') && <p role="alert">Consent could not be verified. Check the company and start again from this page.</p>}
    <dl>
      <dt>Organisation</dt><dd>{data.organisation}</dd>
      <dt>Intuit environment</dt><dd>{data.environment ?? 'Awaiting configuration'}</dd>
      <dt>QuickBooks company</dt><dd>{data.company_ending ? 'ID ending in ' + data.company_ending : 'Awaiting company ID'}</dd>
      <dt>Redirect URI to register with Intuit</dt><dd>{data.redirect_uri ?? 'Awaiting configuration'}</dd>
      <dt>Finance binding</dt><dd>{data.invoice_read_binding} · read an invoice by its ID</dd>
    </dl>
    {!data.configured && <p>{data.missing.length ? 'Still needed in Railway: ' + data.missing.join(', ') :
      'Check the configured environment, company ID and trusted redirect URI in Railway.'}</p>}
    {problem && <p role="alert">{problem}</p>}
    {(data.status === 'disconnected' || data.status === 'reconnect_required') &&
      <Button busy={busy} disabled={!data.configured} onClick={() => void act(false)}>
        {data.status === 'disconnected' ? 'Connect to QuickBooks' : 'Reconnect to QuickBooks'}
      </Button>}
    {data.status !== 'disconnected' && (confirm || data.status === 'revocation_pending' ?
      <><p>Disconnecting pauses Finance invoice reads and revokes this company’s authorization at Intuit.</p>
        <Button kind="reject" busy={busy} onClick={() => void act(true)}>
          {data.status === 'revocation_pending' ? 'Retry disconnect' : 'Confirm disconnect'}</Button>
        {confirm && <Button kind="secondary" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>}</> :
      <Button kind="secondary" disabled={busy} onClick={() => setConfirm(true)}>Disconnect</Button>)}
  </section>;
}

export function AccountingConnection() {
  const me = useMe();
  return me.positions.some((p) => p.role === 'admin') ?
    <ConnectionPanel /> : <p>Only an organisation Admin can manage this connection.</p>;
}

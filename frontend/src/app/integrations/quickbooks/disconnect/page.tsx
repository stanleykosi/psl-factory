import type { Metadata } from 'next';
import Link from 'next/link';

import { PublicDocumentPage } from '@/features/public-pages/PublicDocumentPage';

export const metadata: Metadata = {
  title: 'Disconnect QuickBooks · PSL Factory',
  description: 'Disconnect PSL Factory from PSL’s QuickBooks Online company account.',
};

export default function QuickBooksDisconnectPage() {
  return (
    <PublicDocumentPage
      eyebrow="PSL FACTORY · QUICKBOOKS ONLINE"
      title="Disconnect QuickBooks Online"
      updated="11 December 2026"
      badge="Immediate token revocation · Existing audit history preserved"
      actions={[
        { href: '/integrations/quickbooks/connect', label: 'Reconnect instructions' },
        { href: '/sign-in', label: 'Sign in to PSL Factory', secondary: true },
      ]}
    >
      <section className="pub-section">
        <h2>Disconnecting PSL Factory from QuickBooks Online</h2>
        <p>
          Disconnecting PSL Factory in QuickBooks Online (under <strong>My Apps</strong> → <strong>PSL Factory</strong>{' '}
          → <strong>Disconnect</strong>) immediately revokes the Intuit OAuth token and stops all further QuickBooks
          API requests from PSL Factory.
        </p>
      </section>

      <section className="pub-section">
        <h2>What happens after you disconnect</h2>
        <ul>
          <li>PSL Factory immediately stops reading or syncing data from QuickBooks Online.</li>
          <li>
            Previously recorded operational receipts, approvals, and audit records already stored inside PSL Factory
            remain intact for PSL&rsquo;s statutory accounting audit trail.
          </li>
          <li>
            To remove stored server-side credentials completely or disable the binding in PSL Factory, PSL
            Administration removes the configured QuickBooks credential binding from the production environment.
          </li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>Reconnecting later</h2>
        <p>
          An authorised PSL Administrator or Finance Lead can re-establish the connection at any time via the{' '}
          <Link href="/integrations/quickbooks/connect">Connect or Reconnect</Link> page.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

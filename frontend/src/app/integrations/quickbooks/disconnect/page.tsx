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
      badge="PSL Admin access required"
      actions={[
        { href: '/setup/accounting-connection', label: 'Manage connection in Setup' },
        { href: '/integrations/quickbooks/connect', label: 'Reconnect instructions', secondary: true },
      ]}
    >
      <section className="pub-section">
        <h2>Disconnecting PSL Factory from QuickBooks Online</h2>
        <p>
          Open Accounting connection in Admin Setup and choose Disconnect. The factory pauses invoice reads and asks
          Intuit to revoke the connection. Setup shows Disconnected once Intuit confirms.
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
            If Intuit is unavailable, Setup keeps reads paused and offers Retry disconnect.
          </li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>Reconnecting later</h2>
        <p>
          A PSL Admin can start a new consent request via the{' '}
          <Link href="/integrations/quickbooks/connect">Connect or Reconnect</Link> page.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

import type { Metadata } from 'next';
import Link from 'next/link';

import { PublicDocumentPage } from '@/features/public-pages/PublicDocumentPage';

export const metadata: Metadata = {
  title: 'Connect or Reconnect QuickBooks · PSL Factory',
  description: 'Connect or reconnect PSL Factory to PSL’s internal QuickBooks Online company account.',
};

export default function QuickBooksConnectPage() {
  return (
    <PublicDocumentPage
      eyebrow="PSL FACTORY · QUICKBOOKS ONLINE"
      title="Connect or reconnect QuickBooks Online"
      updated="11 December 2026"
      badge="PSL Admin access required"
      actions={[
        { href: '/setup/accounting-connection', label: 'Open accounting connection' },
        { href: '/sign-in?next=%2Fsetup%2Faccounting-connection', label: 'Sign in as Administrator', secondary: true },
      ]}
    >
      <section className="pub-section">
        <h2>Single-organisation internal connection</h2>
        <p>
          PSL Factory connects exclusively to PSL&rsquo;s own QuickBooks Online company account. External or
          third-party QuickBooks companies are not permitted to connect to this application.
        </p>
      </section>

      <section className="pub-section">
        <h2>How to connect or reconnect</h2>
        <ul>
          <li>Sign in to PSL Factory as an Admin and open Accounting connection in Setup.</li>
          <li>Choose Connect or Reconnect. Sign in to Intuit as a QuickBooks company administrator and approve access to PSL’s company.</li>
          <li>Return to Setup. Connected means the factory checked access to the configured company. Finance can then use its invoice read binding.</li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>Need to revoke access?</h2>
        <p>
          To stop QuickBooks Online access immediately, see the{' '}
          <Link href="/integrations/quickbooks/disconnect">QuickBooks Disconnect</Link> instructions.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

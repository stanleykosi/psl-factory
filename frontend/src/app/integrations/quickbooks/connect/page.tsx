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
      badge="Restricted to PSL Administration and Finance Lead"
      actions={[
        { href: '/setup', label: 'Open PSL Factory Setup' },
        { href: '/sign-in?next=%2Fsetup', label: 'Sign in as Administrator', secondary: true },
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
          <li>Sign in to PSL Factory with an authorised PSL Administrator or Finance Lead account.</li>
          <li>
            Confirm that the Intuit QuickBooks Online OAuth credentials and target company realm are configured in
            PSL&rsquo;s protected production environment.
          </li>
          <li>
            Verify the connection status and accounting bindings under <strong>Setup</strong> before enabling live
            reconciliation reads.
          </li>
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

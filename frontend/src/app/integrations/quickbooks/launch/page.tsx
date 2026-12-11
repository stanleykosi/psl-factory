import type { Metadata } from 'next';

import { PublicDocumentPage } from '@/features/public-pages/PublicDocumentPage';

export const metadata: Metadata = {
  title: 'Launch PSL Factory · QuickBooks Integration',
  description: 'Launch destination for authorised PSL personnel opening PSL Factory from Intuit QuickBooks Online.',
};

export default function QuickBooksLaunchPage() {
  return (
    <PublicDocumentPage
      eyebrow="PSL FACTORY · QUICKBOOKS ONLINE"
      title="Launch PSL Factory"
      updated="11 December 2026"
      badge="Internal PSL application · Sign in with your PSL Factory account"
      actions={[
        { href: '/my-work', label: 'Open My work' },
        { href: '/sign-in', label: 'Sign in', secondary: true },
      ]}
    >
      <section className="pub-section">
        <h2>Internal operations workspace</h2>
        <p>
          PSL Factory is PSL&rsquo;s internal PMO and Finance operations platform. Authorised PSL personnel can open
          their workspace directly below to review project milestones, invoice handoffs, and accounting reconciliation
          records linked to PSL&rsquo;s QuickBooks Online company.
        </p>
      </section>

      <section className="pub-section">
        <h2>Access requirements</h2>
        <p>
          Access is limited to active PSL staff accounts invited by PSL Administration or their department lead. If you
          are not signed in yet, use your PSL sign-in name or work email on the sign-in screen.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

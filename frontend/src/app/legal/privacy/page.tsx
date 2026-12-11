import type { Metadata } from 'next';
import Link from 'next/link';

import { PublicDocumentPage } from '@/features/public-pages/PublicDocumentPage';

export const metadata: Metadata = {
  title: 'Privacy Policy · PSL Factory',
  description: 'Privacy Policy for PSL Factory, an internal operations application operated by PSL.',
};

export default function PrivacyPage() {
  return (
    <PublicDocumentPage
      eyebrow="PSL FACTORY · LEGAL"
      title="Privacy Policy"
      updated="11 December 2026"
      badge="Internal company application — no public user sign-ups or third-party data sales"
      actions={[
        { href: '/legal/eula', label: 'Read End-User License Agreement', secondary: true },
        { href: '/sign-in', label: 'Sign in to PSL Factory' },
      ]}
    >
      <section className="pub-section">
        <h2>1. Who we are and scope of this policy</h2>
        <p>
          PSL Factory is an internal business operations application operated by PSL (10B Admiralty Way, Lagos,
          Nigeria) solely for authorised PSL staff and executives. This Privacy Policy explains how PSL Factory
          collects, uses, stores, and protects business and account data, including data accessed through PSL&rsquo;s
          authorised connection to Intuit QuickBooks Online.
        </p>
      </section>

      <section className="pub-section">
        <h2>2. Data processed by PSL Factory</h2>
        <ul>
          <li>
            <strong>Staff account information:</strong> work name, work email address, sign-in identifier, assigned
            company role (PMO, Finance, CTO, CEO, Admin), and security audit events.
          </li>
          <li>
            <strong>Project and operational records:</strong> project briefs, proposals, scopes of work, meeting
            minutes, issue logs, release evidence, and approval decisions created by authorised PSL staff.
          </li>
          <li>
            <strong>QuickBooks Online accounting data:</strong> when authorised by PSL&rsquo;s QuickBooks
            administrator, bounded accounting records from PSL&rsquo;s own QuickBooks Online company (such as invoice
            references, ledger verification snapshots, customer/project billing status, and accounting schedules).
          </li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>3. How data is used</h2>
        <p>
          All data — including QuickBooks Online data — is used exclusively for PSL&rsquo;s internal project delivery,
          invoice verification, financial reconciliation, audit compliance, and leadership reporting. PSL Factory:
        </p>
        <ul>
          <li>Does not sell, rent, or trade any user or QuickBooks data to third parties.</li>
          <li>Does not use QuickBooks data for advertising, marketing profiling, or cross-customer analytics.</li>
          <li>Does not train external foundation models on PSL&rsquo;s private financial or QuickBooks records.</li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>4. Security and access controls</h2>
        <p>
          PSL Factory enforces HTTPS/TLS encryption in transit, strict server-side role and per-record access controls,
          isolated private file storage, CSRF and session protections, and an append-only audit log of operational and
          financial actions. QuickBooks OAuth credentials are stored strictly in protected server-side secrets and are
          never exposed to client browsers.
        </p>
      </section>

      <section className="pub-section">
        <h2>5. Data retention, disconnection, and deletion</h2>
        <p>
          Operational and accounting audit records are retained in accordance with PSL&rsquo;s corporate and statutory
          record-keeping obligations. PSL&rsquo;s QuickBooks administrator may disconnect PSL Factory from QuickBooks
          Online at any time through the Intuit account settings or via the{' '}
          <Link href="/integrations/quickbooks/disconnect">QuickBooks Disconnect</Link> page, which immediately halts any
          further QuickBooks API access and invalidates active tokens.
        </p>
      </section>

      <section className="pub-section">
        <h2>6. Contact</h2>
        <p>
          For privacy questions, access requests, or data-handling inquiries, contact PSL Administration at 10B
          Admiralty Way, Lagos, Nigeria.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

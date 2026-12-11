import type { Metadata } from 'next';

import { PublicDocumentPage } from '@/features/public-pages/PublicDocumentPage';

export const metadata: Metadata = {
  title: 'End-User License Agreement · PSL Factory',
  description: 'End-User License Agreement for PSL Factory, an internal operations application operated by PSL.',
};

export default function EulaPage() {
  return (
    <PublicDocumentPage
      eyebrow="PSL FACTORY · LEGAL"
      title="End-User License Agreement (EULA)"
      updated="11 December 2026"
      badge="Internal company application — authorised PSL personnel only"
      actions={[
        { href: '/legal/privacy', label: 'Read Privacy Policy', secondary: true },
        { href: '/sign-in', label: 'Sign in to PSL Factory' },
      ]}
    >
      <section className="pub-section">
        <h2>1. Scope and authorised internal use</h2>
        <p>
          PSL Factory (&ldquo;the Application&rdquo;) is a private, internal operations platform owned and operated by
          PSL (&ldquo;the Company&rdquo;, 10B Admiralty Way, Lagos, Nigeria). The Application is provided exclusively
          for authorised employees, officers, and explicitly invited contractors of PSL to manage project delivery,
          project governance, and internal finance operations.
        </p>
        <p>
          The Application is not offered for public registration, commercial resale, or third-party multi-tenant use.
          Access is granted strictly by individual invitation from an authorised PSL administrator or department lead.
        </p>
      </section>

      <section className="pub-section">
        <h2>2. License grant and restrictions</h2>
        <p>
          Subject to your active employment or engagement with PSL and compliance with company policies, PSL grants you
          a limited, non-exclusive, non-transferable, revocable right to access and use the Application solely for your
          assigned business duties. You may not:
        </p>
        <ul>
          <li>Share your credentials, session cookies, or access links with any other person.</li>
          <li>Attempt to bypass role-based permissions, approval chains, or audit controls.</li>
          <li>Copy, reverse engineer, redistribute, or sublicense any part of the Application.</li>
          <li>Export confidential financial, client, or payroll records outside authorised PSL systems.</li>
        </ul>
      </section>

      <section className="pub-section">
        <h2>3. QuickBooks Online integration</h2>
        <p>
          Where enabled by an authorised PSL administrator, the Application connects exclusively to PSL&rsquo;s own
          QuickBooks Online company account via the Intuit QuickBooks Online API to support internal accounting,
          invoicing, reconciliation, and management reporting workflows.
        </p>
        <p>
          The Application does not process consumer card payments, does not connect to the Intuit Payments API, and
          never connects to third-party customer QuickBooks accounts. All actions affecting financial records require
          explicit human review and authorisation under PSL&rsquo;s configured approval rules.
        </p>
      </section>

      <section className="pub-section">
        <h2>4. Audit trail and revocation of access</h2>
        <p>
          All sign-ins, approvals, document submissions, and integration actions are recorded in an append-only
          operational audit log. PSL may suspend or revoke any user&rsquo;s access immediately upon role change,
          departure, or security review. QuickBooks Online access may be disconnected at any time by PSL&rsquo;s
          QuickBooks administrator.
        </p>
      </section>

      <section className="pub-section">
        <h2>5. Intellectual property and confidentiality</h2>
        <p>
          All software, workflows, templates, and records within PSL Factory remain the confidential property of PSL
          and its respective clients. Nothing in this Agreement transfers ownership of any intellectual property or
          company data to an individual user.
        </p>
      </section>

      <section className="pub-section">
        <h2>6. Governing law and contact</h2>
        <p>
          This Agreement is governed by the laws of the Federal Republic of Nigeria. Questions regarding authorised
          access, QuickBooks integration governance, or this Agreement should be directed to PSL Administration at 10B
          Admiralty Way, Lagos, Nigeria.
        </p>
      </section>
    </PublicDocumentPage>
  );
}

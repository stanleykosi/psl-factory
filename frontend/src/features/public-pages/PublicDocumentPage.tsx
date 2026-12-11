import Link from 'next/link';
import type { ReactNode } from 'react';

import './public-pages.css';

export type PublicAction = {
  href: string;
  label: string;
  secondary?: boolean;
};

type Props = {
  eyebrow: string;
  title: string;
  updated: string;
  badge?: string;
  actions?: PublicAction[];
  children: ReactNode;
};

export function PublicDocumentPage({ eyebrow, title, updated, badge, actions, children }: Props) {
  return (
    <main className="pub-page">
      <article className="pub-card">
        <header className="pub-header">
          <span className="pub-brand">{eyebrow}</span>
          <h1 className="pub-title">{title}</h1>
          <p className="pub-meta">PSL Product Studio · 10B Admiralty Way, Lagos, Nigeria · Effective {updated}</p>
          {badge && <p className="pub-badge">{badge}</p>}
        </header>

        <div className="pub-body">{children}</div>

        {actions && actions.length > 0 && (
          <div className="pub-actions">
            {actions.map((action) => (
              <Link
                key={action.href}
                href={action.href}
                className={action.secondary ? 'psl-btn psl-btn--secondary' : 'psl-btn'}
              >
                {action.label}
              </Link>
            ))}
          </div>
        )}
      </article>

      <footer className="pub-footer">
        <span>PSL Factory — Internal operations application for authorised PSL personnel only.</span>
        <nav className="pub-footer__links" aria-label="Legal and integration links">
          <Link href="/legal/eula">End-User License Agreement</Link>
          <Link href="/legal/privacy">Privacy Policy</Link>
          <Link href="/integrations/quickbooks/connect">QuickBooks Connect</Link>
          <Link href="/integrations/quickbooks/disconnect">QuickBooks Disconnect</Link>
          <Link href="/sign-in">Sign in</Link>
        </nav>
      </footer>
    </main>
  );
}

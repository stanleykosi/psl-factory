// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import QuickBooksConnectPage from '@/app/integrations/quickbooks/connect/page';
import QuickBooksDisconnectPage from '@/app/integrations/quickbooks/disconnect/page';
import QuickBooksLaunchPage from '@/app/integrations/quickbooks/launch/page';
import EulaPage from '@/app/legal/eula/page';
import PrivacyPage from '@/app/legal/privacy/page';
import { PUBLIC_PATHS } from '@/shell/AppShell';

afterEach(cleanup);

describe('Public legal and QuickBooks integration pages', () => {
  it('registers all five Intuit-required routes as public paths outside the authenticated shell', () => {
    for (const path of [
      '/legal/eula',
      '/legal/privacy',
      '/integrations/quickbooks/launch',
      '/integrations/quickbooks/connect',
      '/integrations/quickbooks/disconnect',
    ]) {
      expect(PUBLIC_PATHS).toContain(path);
    }
  });

  it('renders the EULA page as an internal PSL application agreement', () => {
    render(<EulaPage />);
    expect(screen.getByRole('heading', { level: 1, name: /End-User License Agreement/i })).toBeTruthy();
    expect(screen.getByText(/PSL Product Studio · 10B Admiralty Way, Lagos, Nigeria · Effective/i)).toBeTruthy();
    expect(screen.getByText(/does not connect to the Intuit Payments API/i)).toBeTruthy();
  });

  it('renders the Privacy Policy page with QuickBooks data handling terms', () => {
    render(<PrivacyPage />);
    expect(screen.getByRole('heading', { level: 1, name: /Privacy Policy/i })).toBeTruthy();
    expect(screen.getByText(/Does not sell, rent, or trade any user or QuickBooks data/i)).toBeTruthy();
  });

  it('renders the QuickBooks Launch, Connect, and Disconnect pages cleanly', () => {
    const { unmount: u1 } = render(<QuickBooksLaunchPage />);
    expect(screen.getByRole('heading', { level: 1, name: /Launch PSL Factory/i })).toBeTruthy();
    u1();

    const { unmount: u2 } = render(<QuickBooksConnectPage />);
    expect(screen.getByRole('heading', { level: 1, name: /Connect or reconnect QuickBooks Online/i })).toBeTruthy();
    u2();

    render(<QuickBooksDisconnectPage />);
    expect(screen.getByRole('heading', { level: 1, name: /Disconnect QuickBooks Online/i })).toBeTruthy();
  });
});

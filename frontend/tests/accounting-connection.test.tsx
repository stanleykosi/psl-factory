// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AccountingConnection } from '@/features/setup/accounting-connection/AccountingConnection';
import { setCsrfToken } from '@/api/client';

const session = vi.hoisted(() => ({ role: 'admin' }));
vi.mock('@/shell/AppShell', () => ({ useMe: () => ({ positions: [{ role: session.role, mode: 'administrator' }] }) }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/setup/accounting-connection' }));
const status = { configured: true, status: 'connected', organisation: 'sample', environment: 'sandbox',
  company_ending: '0123', redirect_uri: 'https://factory.example/api/v1/integrations/quickbooks/callback',
  missing: [], invoice_read_binding: 'psl-oauth' };
afterEach(() => { cleanup(); session.role = 'admin'; vi.unstubAllGlobals(); });

describe('Admin accounting connection', () => {
  it.each([
    ['disconnected', 'Connect to QuickBooks'],
    ['reconnect_required', 'Reconnect to QuickBooks'],
  ])('starts consent from %s through the protected API', async (connectionStatus, label) => {
    setCsrfToken('csrf-test');
    const destination = '#consent-' + connectionStatus;
    const transport = vi.fn(async (request: Request) => {
      if (request.method === 'GET') return Response.json({ ...status, status: connectionStatus });
      expect(request.method).toBe('POST');
      expect(new URL(request.url).pathname).toBe('/api/v1/setup/accounting-connection/authorize');
      expect(request.headers.get('X-CSRFToken')).toBe('csrf-test');
      return Response.json({ authorize_url: destination });
    });
    vi.stubGlobal('fetch', transport);
    render(<AccountingConnection />);
    fireEvent.click(await screen.findByRole('button', { name: label }));
    await waitFor(() => expect(window.location.hash).toBe(destination));
    window.history.replaceState(null, '', window.location.pathname);
  });

  it('shows the Finance binding and asks for confirmation before revocation', async () => {
    let disconnected = false;
    setCsrfToken('csrf-test');
    const transport = vi.fn(async (r: Request) => {
      if (r.method === 'POST') {
        expect(new URL(r.url).pathname).toBe('/api/v1/setup/accounting-connection/disconnect');
        expect(r.headers.get('X-CSRFToken')).toBe('csrf-test');
        disconnected = true;
      }
      return Response.json({ ...status, status: disconnected ? 'disconnected' : 'connected' });
    });
    vi.stubGlobal('fetch', transport);
    render(<AccountingConnection />);
    expect(await screen.findByText(/psl-oauth/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    expect(disconnected).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm disconnect' }));
    expect(await screen.findByRole('button', { name: 'Connect to QuickBooks' })).toBeTruthy();
    expect(disconnected).toBe(true);
  });

  it('shows the exact missing setting and holds the connect button', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...status, status: 'disconnected', configured: false,
      missing: ['PSL_QBO_CLIENT_SECRET'] })));
    render(<AccountingConnection />);
    expect(await screen.findByText(/PSL_QBO_CLIENT_SECRET/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Connect to QuickBooks' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('leaves the binding and its controls private to administrators', async () => {
    session.role = 'finance-lead';
    const transport = vi.fn();
    vi.stubGlobal('fetch', transport);
    render(<AccountingConnection />);
    await waitFor(() => expect(screen.getByText(/Only an organisation Admin/)).toBeTruthy());
    expect(transport).not.toHaveBeenCalled();
  });
});

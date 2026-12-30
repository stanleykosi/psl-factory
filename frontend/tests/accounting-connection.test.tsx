// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AccountingConnection } from '@/features/setup/accounting-connection/AccountingConnection';
import { setCsrfToken } from '@/api/client';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(), usePathname: () => '/setup/accounting-connection' }));
const status = { configured: true, status: 'connected', can_manage: true, sample: false, organisation: 'sample', environment: 'sandbox',
  company_ending: '0123', redirect_uri: 'https://factory.example/api/v1/integrations/quickbooks/callback',
  missing: [], invoice_read_binding: 'psl-oauth', company_name: 'Sample Ltd', connected_by: 'Ada Admin', connected_at: '2026-12-11T13:20:00Z',
  access_until: '2026-12-01T09:00:00Z', refresh_until: '2027-03-30T09:00:00Z', waiting_at_intuit: false, disconnected_by: null, disconnected_at: null,
  reads: { invoices: { at: '2026-12-14T08:12:00Z', through: null }, company: { at: '2026-12-12T15:40:00Z', through: '2026-11-30' }, receivables: null } };
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const answer = (more: object) => vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...status, ...more })));

describe('the accounting connection tab', () => {
  it.each([
    ['disconnected', 'Connect to QuickBooks'],
    ['reconnect_required', 'Reconnect to QuickBooks'],
  ])('starts consent from %s through the protected API', async (connectionStatus, label) => {
    setCsrfToken('csrf-test');
    const destination = '#consent-' + connectionStatus;
    const transport = vi.fn(async (request: Request) => {
      if (request.method === 'GET') return Response.json({ ...status, status: connectionStatus, company_name: null });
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

  it('draws the connected board from what the server holds, and says when it holds nothing', async () => {
    answer({ company_name: null });
    render(<AccountingConnection />);
    expect(await screen.findByText('Ada Admin · 11 Dec 2026, 14:20')).toBeTruthy();
    expect(screen.getByText('Test books (sandbox)')).toBeTruthy();
    // the sign-in's own date; the short pass the server renews by itself (here already past) is never shown
    expect(screen.getByText('Signed in until 30 March 2027. PSL Factory renews its short pass by itself.')).toBeTruthy();
    expect(screen.queryByText(/\b1 Dec 2026/)).toBeNull();
    expect(screen.getAllByText('Not recorded yet').length).toBeGreaterThanOrEqual(2);           // company name and last checked
    expect(screen.getByText('14 Dec 2026, 09:12')).toBeTruthy();                                 // invoices last read
    expect(screen.getAllByText('To 30 Nov 2026').length).toBeGreaterThan(0);
    expect(screen.getByRole('table')).toBeTruthy();
  });

  it('asks for confirmation before revoking, then shows not connected with who disconnected', async () => {
    let gone = false;
    setCsrfToken('csrf-test');
    vi.stubGlobal('fetch', vi.fn(async (r: Request) => {
      if (r.method === 'POST') {
        expect(new URL(r.url).pathname).toBe('/api/v1/setup/accounting-connection/disconnect');
        gone = true;
      }
      return Response.json(gone ? { ...status, status: 'disconnected', company_name: null, connected_by: null, connected_at: null, reads: null, disconnected_by: 'Ada Admin', disconnected_at: '2026-12-14T10:00:00Z' } : status);
    }));
    render(<AccountingConnection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Disconnect' }));
    expect(gone).toBe(false);
    expect(screen.getByText('Disconnect QuickBooks?')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm disconnect' }));
    expect(await screen.findByText(/Disconnected by Ada Admin on 14 Dec 2026, 11:00/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect to QuickBooks' })).toBeTruthy();
  });

  it('offers Retry disconnect while Intuit has not confirmed', async () => {
    answer({ status: 'revocation_pending' });
    render(<AccountingConnection />);
    expect(await screen.findByRole('button', { name: 'Retry disconnect' })).toBeTruthy();
    expect(screen.getByText('If Intuit can’t be reached')).toBeTruthy();
  });

  it('says what is still needed and holds the connect button when set-up is unfinished', async () => {
    answer({ status: 'disconnected', configured: false, missing: ['PSL_QBO_CLIENT_SECRET'], reads: null, company_name: null });
    render(<AccountingConnection />);
    expect(await screen.findByText('Intuit app keys: not entered yet')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Connect to QuickBooks' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the needs-attention board with Reconnect', async () => {
    answer({ status: 'reconnect_required' });
    render(<AccountingConnection />);
    expect(await screen.findByText('Finance can’t read QuickBooks right now. Invoice checks and reports are paused.')).toBeTruthy();
    expect(screen.getByText('Paused since').nextSibling?.textContent).toBe('Not recorded yet');
    expect(screen.getByText('Other problems you might see')).toBeTruthy();
  });

  it('shows the waiting-at-Intuit board when the server says a consent is open', async () => {
    answer({ status: 'disconnected', waiting_at_intuit: true, company_name: null, reads: null });
    render(<AccountingConnection />);
    expect(await screen.findByText('Waiting for you at Intuit')).toBeTruthy();
  });

  it('shows a member who is not an Admin the read-only board, with the buttons off', async () => {
    answer({ can_manage: false, redirect_uri: null });
    render(<AccountingConnection />);
    expect(await screen.findByText(/Only a PSL Admin can connect, reconnect or disconnect QuickBooks/)).toBeTruthy();
    for (const name of ['Connect to QuickBooks', 'Disconnect']) expect((screen.getByRole('button', { name }) as HTMLButtonElement).disabled).toBe(true);
  });
});

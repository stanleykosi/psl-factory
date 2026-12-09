// @vitest-environment jsdom
// The Issues tab's workbook card: linked, not linked, and PSL's Microsoft 365 connection missing; and the follow-up words per row.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { IssueWorkbookCard } from '@/features/projects/IssueWorkbookCard';
import { ago, cardOf, MISSING_CONNECTION } from '@/features/projects/issueWorkbook';

// @ts-expect-error plain ESM module without type declarations
import { issueRecord, resetIssueRecord, workbookRoute } from '../mock/issue-record.mjs';

vi.mock('next/navigation', () => ({ usePathname: () => '/projects/P-0101/registers', useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const CASE = 'P-0101';
let mode: string;
const reload = vi.fn(async () => undefined);
const upload = vi.fn();

beforeEach(() => {
  resetIssueRecord();
  mode = 'none';
  reload.mockClear();
  upload.mockClear();
  setCsrfToken('tok');
  vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === '/api/v1/session') return json(200, { csrf_token: 'tok', signed_in: true, next_url: '/' });
    if (/\/issues\/workbook/.test(url.pathname)) {
      const r = workbookRoute({ method: request.method.toLowerCase(), url, cookies: { psl_mock_workbook: mode } });
      return json(r.status, r.body);
    }
    const raw = request.method === 'POST' ? await request.clone().text() : '';
    const r = issueRecord({ method: request.method.toLowerCase(), url, raw, persona: 'pm', cookies: {}, canSee: () => true });
    return json(r.status, r.body);
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const card = () => render(<IssueWorkbookCard caseId={CASE} reloadList={reload} onUpload={upload} />);

describe('the card in words', () => {
  it('says how long ago, in plain words', () => {
    const now = new Date('2026-12-08T12:00:00Z');
    expect(ago(null, now)).toBe('not checked yet');
    expect(ago('2026-12-08T11:59:40Z', now)).toBe('just now');
    expect(ago('2026-12-08T11:55:00Z', now)).toBe('5 minutes ago');
    expect(ago('2026-12-08T09:00:00Z', now)).toBe('3 hours ago');
    expect(ago('2026-12-05T12:00:00Z', now)).toBe('3 days ago');
  });
  it('is linked, not linked, or missing the connection, and a failed read is said', () => {
    const base = { connection: 'ready', can_link: true, interval_minutes: 5 } as const;
    expect(cardOf({ ...base, link: { name: 'W.xlsx', checked_at: '2026-12-08T11:00:00Z', ok: false, message: 'Microsoft 365 answered 403.' } }, new Date('2026-12-08T12:00:00Z'))).toEqual({ kind: 'linked', name: 'W.xlsx', checked: '1 hour ago', problem: 'Microsoft 365 answered 403.' });
    expect(cardOf({ ...base, link: null })).toEqual({ kind: 'not_linked', canLink: true });
    expect(cardOf({ ...base, connection: 'missing', link: null })).toEqual({ kind: 'missing_connection' });
  });
});

describe('the card', () => {
  it('not linked: offers Link a workbook and Upload a copy', async () => {
    card();
    await screen.findByText('No workbook linked');
    expect((screen.getByRole('button', { name: 'Link a workbook' }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Upload a copy' }));
    expect(upload).toHaveBeenCalledTimes(1);
  });

  it('linked: names the workbook and when it was checked, and Check now reads it again', async () => {
    mode = 'linked';
    card();
    await screen.findByText(/Linked to Support issues\.xlsx/);
    expect(screen.getByText(/checked 5 minutes ago/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Check now' }));
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(screen.getByText(/checked just now/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Change' })).toBeTruthy();
  });

  it('connection missing: says so in plain words and disables Link', async () => {
    mode = 'missing';
    card();
    await screen.findByText(MISSING_CONNECTION);
    expect((screen.getByRole('button', { name: 'Link a workbook' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'Upload a copy' })).toBeTruthy();
  });

  it('linking sends the share link with the current revision and then shows the workbook', async () => {
    card();
    fireEvent.click(await screen.findByRole('button', { name: 'Link a workbook' }));
    fireEvent.change(await screen.findByLabelText('Share link'), { target: { value: 'https://psl.sharepoint.com/:x:/s/pmo/abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Link workbook' }));
    await screen.findByText(/Linked to Support issues\.xlsx/);
    expect(reload).toHaveBeenCalled();
  });
});

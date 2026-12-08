// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { ImportIssueWorkbookDrawer } from '@/features/projects/ImportIssueWorkbookDrawer';
import { bodyOf, EMPTY_DRAFT } from '@/features/projects/recordIssue';
import { SupportContract } from '@/features/projects/SupportContract';

vi.mock('next/navigation', () => ({ usePathname: () => '/projects/P-0101/registers', useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

describe('PSL issue tracker template frontend', () => {
  beforeEach(() => setCsrfToken('tok'));
  afterEach(() => {
    vi.unstubAllGlobals();
    setCsrfToken(null);
  });

  it('includes optional PSL template fields in RecordBody only when provided', () => {
    const rich = bodyOf({
      ...EMPTY_DRAFT,
      reference: 'ISS-701',
      title: 'OTP timeout',
      kind: 'Bug',
      module: 'Joint Account',
      description: 'OTP expires before delivery.',
      assigned_engineer: 'Eng A / Eng B',
      date_opened: '2026-03-12',
      jira_ticket: 'ENG-12',
      screenshot_id: 44,
      owner: '5',
      next_action: 'Inspect gateway logs',
      evidence: '9',
      note: 'Observed during UAT',
    }, 3);
    expect(rich).toMatchObject({
      reference: 'ISS-701',
      module: 'Joint Account',
      description: 'OTP expires before delivery.',
      assigned_engineer: 'Eng A / Eng B',
      date_opened: '2026-03-12',
      jira_ticket: 'ENG-12',
      screenshot_id: 44,
    });
  });

  it('imports an uploaded .xlsx workbook and displays the verified summary', async () => {
    const reload = vi.fn(async () => undefined);
    vi.stubGlobal('fetch', vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      if (request.method === 'GET' && url.pathname.endsWith('/issues')) {
        return json(200, { case_revision: 4, issues: [], next_before: null, owners: [{ id: 5, name: 'Ada PMO' }], proofs: [] });
      }
      if (request.method === 'POST' && url.pathname.endsWith('/issues/import')) {
        return json(201, {
          case_revision: 5,
          filename: 'tracker.xlsx',
          evidence_id: 12,
          created: 3,
          updated: 1,
          skipped: 2,
          screenshots_imported: 1,
          sheets: [{ sheet: 'General', rows: 2 }, { sheet: 'Joint Account', rows: 4 }],
          issue_ids: [1, 2, 3],
        });
      }
      return json(404, { code: 'not_found', message: 'Not found' });
    }));

    render(<ImportIssueWorkbookDrawer caseId="P-0101" reloadList={reload} onClose={vi.fn()} pathname="/projects/P-0101/registers" />);
    await screen.findByRole('button', { name: 'Import workbook' });

    fireEvent.click(screen.getByRole('combobox', { name: /Default responsible owner/ }));
    fireEvent.click(await screen.findByRole('option', { name: 'Ada PMO' }));

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeTruthy();
    const file = new File(['xlsx-bytes'], 'tracker.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    fireEvent.change(fileInput, { target: { files: [file] } });

    fireEvent.click(screen.getByRole('button', { name: 'Import workbook' }));

    await screen.findByText(/Imported tracker\.xlsx/);
    expect(screen.getByText(/Created 3, updated 1, skipped 2, screenshots stored: 1/)).toBeTruthy();
    expect(screen.getByText(/Joint Account: 4 issues/)).toBeTruthy();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('displays rich PSL tracker columns alongside verified Jira tickets in SupportContract', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({
      state: 'received',
      support_issues_active: true,
      case_id: 'test',
      dossier_id: 1,
      revision: 1,
      can_edit: false,
      can_confirm: false,
      hold: null,
      contract: null,
      terms: null,
      receipt: null,
      trackers: [{
        state: 'current',
        count: 1,
        last_success: null,
        items: [{
          reference: 'General#2',
          title: 'Transfer timeout',
          description: 'Submit times out on mobile',
          status: 'In Progress',
          module: 'General',
          issue_type: 'Enhancement',
          engineer_assigned: 'Eng A / Eng B',
          date_opened: '2026-03-12',
          has_screenshot: true,
          jira: { key: 'ENG-12', url: 'https://psl-example.atlassian.net/browse/ENG-12' },
        }],
      }],
    })));
    render(<SupportContract caseId="test" dossierId={1} onSaved={() => undefined} />);
    fireEvent.click(await screen.findByText('View tracker issues'));
    expect(screen.getByText(/Transfer timeout/)).toBeTruthy();
    expect(screen.getByText(/Enhancement · Eng A \/ Eng B · Opened 2026-03-12 · Screenshot/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Engineering ticket ENG-12' }).getAttribute('href'))
      .toBe('https://psl-example.atlassian.net/browse/ENG-12');
  });
});

// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { SupportContract } from '@/features/projects/SupportContract';

afterEach(() => vi.unstubAllGlobals());

function openHandover(received: boolean) {
  const trackers = [{ state: 'current', count: 3, last_success: null, items: [
    { reference: 'S1', status: 'Open', description: 'Support can help' },
    { reference: 'S2', status: 'Open', description: 'Engineering is working on a fix',
      jira: { key: 'ENG-2', url: 'https://psl-example.atlassian.net/browse/ENG-2' } },
    { reference: 'S3', status: 'Open', description: 'Ticket awaiting verification',
      jira: { key: 'ENG-3', url: null } },
  ] }];
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    state: received ? 'received' : 'direct', support_issues_active: received,
    case_id: 'test', dossier_id: 1, revision: 1, can_edit: false, can_confirm: false,
    hold: null, contract: null, terms: null, receipt: null, trackers,
  })));
  render(<SupportContract caseId="test" dossierId={1} onSaved={() => undefined} />);
}

it('shows the workbook rows and opens only a confirmed Engineering ticket', async () => {
  openHandover(true);
  fireEvent.click(await screen.findByText('View tracker issues'));
  expect(screen.getByText(/Support can help/)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Engineering ticket ENG-2' }).getAttribute('href'))
    .toBe('https://psl-example.atlassian.net/browse/ENG-2');
  expect(screen.getByText(/Workbook ticket ENG-3/)).toBeTruthy();
  expect(screen.getAllByRole('link')).toHaveLength(1);
});

it('keeps the Support workbook off a direct client handover', async () => {
  openHandover(false);
  await screen.findByText('Direct handover to the client');
  expect(screen.queryByRole('heading', { name: 'Support issues' })).toBeNull();
});

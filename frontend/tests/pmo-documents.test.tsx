// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ChangeDocumentReview, DocumentReview } from '@/features/pmo-documents/DocumentReview';

afterEach(cleanup);

describe('PMO comparison alongside the original decision', () => {
  const check = { id: 8, name: 'scope.pdf', status: 'queued' as const, message: 'Waiting for the document check.', findings: [] };

  it('has no controls when there is no visible file, including on earlier API versions', () => {
    const view = render(<DocumentReview reload={vi.fn()} />);
    expect(view.container.childNodes).toHaveLength(0);
    view.rerender(<DocumentReview checks={[]} reload={vi.fn()} />);
    expect(view.container.childNodes).toHaveLength(0);
  });

  it('refreshes a pending comparison and shows both sources without offering an approval', () => {
    const reload = vi.fn();
    const view = render(<DocumentReview checks={[check]} reload={reload} />);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh document check' }));
    expect(reload).toHaveBeenCalledTimes(1);
    view.rerender(<DocumentReview checks={[{
      ...check, status: 'complete', message: 'Compare the two clauses.',
      findings: [{
        difference: 'The client added an app.', why: 'This changes the scope.',
        upload: { location: 'Page 1', excerpt: 'Website and app' },
        approved: { location: 'Scope', excerpt: 'Website only' },
      }],
    }]} reload={reload} />);
    fireEvent.click(screen.getByText('The client added an app.'));
    expect(screen.getByText('Website and app')).toBeTruthy();
    expect(screen.getByText('Website only')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
    view.rerender(<DocumentReview checks={[{ ...check, status: 'needs_review', message: 'The approved source changed.' }]} reload={reload} />);
    expect(screen.getByText('The approved source changed.')).toBeTruthy();
    expect(screen.queryByText('Website and app')).toBeNull();
  });

  it.each(['change', 'emergency'] as const)('only allows uploads for an open and authorised %s', (kind) => {
    const props = { kind, workId: 42, reload: vi.fn(), disabled: false };
    const change = { case_revision: 18, change_version_id: 3, can_upload_document_check: true };
    const view = render(<ChangeDocumentReview {...props} change={change} />);
    expect(view.container.querySelector('input[type=file]')?.getAttribute('accept')).toMatch(/\.pdf.*\.docx/);
    view.rerender(<ChangeDocumentReview {...props} disabled change={change} />);
    expect(view.container.querySelector('input[type=file]')).toBeNull();
    view.rerender(<ChangeDocumentReview {...props} change={{ ...change, can_upload_document_check: false }} />);
    expect(view.container.querySelector('input[type=file]')).toBeNull();
  });
});

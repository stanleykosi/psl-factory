// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Blob as NodeBlob, File as NodeFile } from 'node:buffer';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { errorFromResponse, networkError } from '@/api/errors';
import { ChangeDocumentReview, DocumentReview, DocumentUpload } from '@/features/pmo-documents/DocumentReview';
import { resetScopedWriteLocks } from '@/features/workspace/useWriteLock';

afterEach(() => {
  cleanup();
  resetScopedWriteLocks();
  setCsrfToken(null);
  vi.unstubAllGlobals();
});

function chooseFile(container: HTMLElement) {
  const file = new NodeFile(['Change for comparison'], 'scope.pdf', { type: 'application/pdf' });
  fireEvent.change(container.querySelector('input[type=file]')!, { target: { files: [file] } });
}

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

  it.each(['change', 'emergency'] as const)('posts the exact %s version once, even if the refresh fails', async (kind) => {
    // The fetch client needs the same multipart implementation as Request.
    vi.stubGlobal('Blob', NodeBlob);
    vi.stubGlobal('File', NodeFile);
    vi.stubGlobal('FormData', Object.getPrototypeOf(await new Response(new URLSearchParams()).formData()).constructor);
    setCsrfToken('test-session');
    const submit = vi.fn<(request: Request) => Promise<Response>>()
      .mockResolvedValueOnce(Response.json({ id: 8 }, { status: 201 }));
    vi.stubGlobal('fetch', submit);
    const reload = vi.fn().mockResolvedValueOnce(null).mockResolvedValue({ id: 42 });
    const change = { case_revision: 18, change_version_id: 3, can_upload_document_check: true };
    const props = { kind, workId: 42, change, reload, disabled: false };
    const view = render(<ChangeDocumentReview {...props} />);
    chooseFile(view.container);
    expect((await screen.findByRole('alert')).textContent).toMatch(/File saved/);
    const request = submit.mock.calls[0][0];
    expect(new URL(request.url).pathname).toBe(`/api/v1/work/42/${kind}/document-check`);
    expect(request.method).toBe('POST');
    expect(request.headers.get('X-CSRFToken')).toBe('test-session');
    const body = await request.formData();
    expect([body.get('case_revision'), body.get('change_version_id')]).toEqual(['18', '3']);
    expect((body.get('file') as File).name).toBe('scope.pdf');
    expect(await (body.get('file') as File).text()).toBe('Change for comparison');
    view.unmount();
    const again = render(<ChangeDocumentReview {...props} />);
    expect(again.container.querySelector('input[type=file]')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh work' }));
    await waitFor(() => expect(again.container.querySelector('input[type=file]')).toBeTruthy());
    expect(reload).toHaveBeenCalledTimes(2);
    expect(submit).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['a lost response', networkError(), /could not confirm/],
    ['a stale revision', errorFromResponse(409, { code: 'stale_version', message: 'Record changed.' }), /work has changed/],
  ] as const)('holds the signed proof until a fresh read after %s', async (_label, problem, warning) => {
    const upload = vi.fn().mockRejectedValueOnce(problem);
    const reload = vi.fn().mockRejectedValueOnce(networkError()).mockResolvedValue({ id: 22 });
    const props = { label: 'Signed proof', upload, reload };
    const view = render(<DocumentUpload {...props} scope="signed:22" />);
    chooseFile(view.container);
    expect((await screen.findByRole('alert')).textContent).toMatch(warning);
    view.rerender(<DocumentUpload {...props} scope="signed:23" />);
    expect(view.container.querySelector('input[type=file]')).toBeTruthy();
    view.rerender(<DocumentUpload {...props} scope="signed:22" />);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh work' }));
    await screen.findByRole('button', { name: 'Refresh work' });
    expect(view.container.querySelector('input[type=file]')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh work' }));
    await waitFor(() => expect(view.container.querySelector('input[type=file]')).toBeTruthy());
    expect(upload).toHaveBeenCalledTimes(1);
    expect(reload).toHaveBeenCalledTimes(2);
  });
});

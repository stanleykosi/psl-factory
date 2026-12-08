'use client';

// /setup/templates (SCR-34-desktop, SCR-34-mobile), the organisation's (5 Dec 2026): its home workspace holds the templates once and
// every project has the same current version, so there is no workspace to choose. Every element comes from a returned field. `sample` is read, never set: the tag and banner show only for a template the API
// says is a test template. Replacing a version sends the file with its proof; the new version shows only once the re-read lists it.
import { Suspense, useEffect, useReducer, useRef, useState } from 'react';

import { ApiError } from '@/api/errors';
import { Button, Callout, EmptyState, PageTitle, SampleLabel, SearchField, ShowMore, Table, useToast } from '@/components';

import type { ReplacedTemplate, TemplateItem } from './api';
import { OutcomeNotice, type Notice } from './Notice';
import { SetupReadState } from './ReadStates';
import { ScopedPage } from './SetupScope';
import { PagingNotes, useSetupPaging, useSetupPhoneBack, useSetupRead } from './SetupFrame';
import { kindWord, NO_UPLOAD, ownDownload, updatedText } from './templates';
import { TemplateUploadPanel } from './TemplateUploadPanel';
import { SendingPanel } from './SendingPanel';
import { SowSetupPanel } from './SowSetupPanel';
import { useTemplates } from './useTemplates';

export function TemplatesPageView() {
  return (
    <Suspense>
      <ScopedPage home>{({ caseId }) => <TemplatesBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function TemplatesBody({ caseId }: { caseId: string }) {
  const { state, paged, page, retry, refresh, loadMore } = useTemplates(caseId);
  const { items, paging, notes } = useSetupPaging(paged, loadMore, 'templates');
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  const [open, setOpen] = useState<number | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [query, setQuery] = useState('');
  const toast = useToast();
  const focus = useRef<number | null>(null);
  const [, moveFocus] = useReducer((n: number) => n + 1, 0);

  // Runs after every render: a requested focus lands once the re-read rows are on the page.
  useEffect(() => {
    const target = focus.current;
    if (target === null) return;
    focus.current = null;
    const found = Array.from(document.querySelectorAll<HTMLElement>('[data-name-for]')).filter((el) => el.getAttribute('data-name-for') === String(target));
    (found.find((el) => el.getClientRects().length > 0) ?? found[0])?.focus();
  });

  if (!page || state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the templates" />;

  const empty = items.length === 0;
  const hasMore = paged.status === 'ready' && Boolean(paged.nextCursor);
  const sampleCount = items.filter((row) => row.sample).length;
  const allSample = !empty && !hasMore && sampleCount === items.length;
  const needle = query.trim().toLowerCase();
  const matching = needle ? items.filter((row) => row.name.toLowerCase().includes(needle)) : items;

  const close = (id: number) => {
    setOpen(null);
    focus.current = id;
    moveFocus();
  };

  const sent = async (row: TemplateItem, result: ReplacedTemplate) => {
    const fresh = await refresh();
    if (fresh instanceof ApiError) {
      setNotice({ tone: 'warning', text: 'Sent. We couldn’t refresh the list; reload the page to see the new version.' });
    } else {
      const now = fresh.items.find((r) => r.id === result.template_id);
      if (now) {
        setNotice(null);
        toast.show(`Version ${now.version} of ${now.name} is now listed.`);
      } else {
        setNotice({ tone: 'warning', text: 'Sent. The new version isn’t on the first page; use Show more to look for it.' });
      }
    }
    close(row.id);
  };

  const check = async () => !((await refresh()) instanceof ApiError);

  const panelFor = (row: TemplateItem) =>
    open === row.id && page.can_upload ? (
      <TemplateUploadPanel
        key={row.id}
        caseId={caseId}
        row={row}
        read={page}
        onSent={(result) => void sent(row, result)}
        onStale={() => void refresh()}
        onCheck={check}
        onCancel={() => close(row.id)}
      />
    ) : null;

  const uploadButton = (row: TemplateItem, asLink: boolean) => (
    <Button
      kind={asLink ? 'text' : 'secondary'}
      block={!asLink}
      disabled={!page.can_upload}
      reason={page.can_upload ? undefined : NO_UPLOAD}
      aria-expanded={open === row.id}
      onClick={() => {
        setNotice(null);
        setOpen(row.id);
      }}
    >
      Upload new version
    </Button>
  );
  const name = (row: TemplateItem) => (
    <strong className="setup-name" tabIndex={-1} data-name-for={String(row.id)}>
      {row.name}
    </strong>
  );
  const badge = (row: TemplateItem) => row.sample && <SampleLabel kind="test" />;
  const download = (row: TemplateItem) => {
    const href = ownDownload(row.download_url);
    return href ? (
      <a className="psl-link" href={href} aria-label={`Download ${row.name}`}>
        Download
      </a>
    ) : null;
  };
  const meta = (row: TemplateItem) => (
    <>
      <span className="setup-meta">
        Version {row.version} · {kindWord(row.document_type)}
      </span>
      <span className="setup-meta setup-meta--more">{updatedText(row)}</span>
    </>
  );
  const banner = allSample
    ? 'Every document currently uses a test template. When PSL supplies its real template, upload it here; documents already sent keep the template they were made with.'
    : 'Some documents use a test template. When PSL supplies its real template, upload it here; documents already sent keep the template they were made with.';

  return (
    <>
      <SowSetupPanel caseId={caseId} />
      <SendingPanel caseId={caseId} />
      <div className="setup-page setup-desktop">
        {empty ? (
          <EmptyState title="No templates to show.">Document templates your role may read will appear here.</EmptyState>
        ) : (
          <>
            {sampleCount > 0 && <Callout kind="warning">{banner}</Callout>}
            {notice && <OutcomeNotice notice={notice} />}
            <div role="search" className="psl-toolbar">
              <SearchField label="Search" fieldClassName="setup-search" placeholder="Search templates" value={query} onChange={setQuery} />
              {hasMore && needle && <span className="setup-more">Searching the {items.length} shown</span>}
              <span className="setup-counts">
                <span className="setup-more">
                  {items.length} {hasMore ? 'SHOWN' : 'TEMPLATES'} · {sampleCount} TEST
                </span>
              </span>
            </div>
            <Table
              caption="Document templates"
              className="setup-table setup-table--templates"
              columns={[
                {
                  key: 'document',
                  header: 'DOCUMENT',
                  cell: (row) => (
                    <div className="setup-docname">
                      {name(row)}
                      <span className="setup-meta">
                        Version {row.version} · {kindWord(row.document_type)}
                      </span>
                      <span className="setup-meta setup-docname__history">{updatedText(row)}</span>
                    </div>
                  ),
                },
                { key: 'status', header: 'STATUS', cell: (row) => badge(row) },
                { key: 'download', header: 'Download', hideHeader: true, cell: (row) => download(row) },
                { key: 'action', header: 'Action', hideHeader: true, cell: (row) => <div className="setup-actioncell">{uploadButton(row, true)}</div> },
              ]}
              rows={matching}
              rowKey={(row) => String(row.id)}
              empty="No templates match your search."
              paging={paging}
              expanded={(row) => panelFor(row)}
            />
            <PagingNotes notes={notes} />
          </>
        )}
      </div>

      <div className="setup-page setup-phone">
        <PageTitle phoneSize={22}>Templates</PageTitle>
        {empty ? (
          <EmptyState title="No templates to show.">Document templates your role may read will appear here.</EmptyState>
        ) : (
          <>
            {sampleCount > 0 && <Callout kind="warning">{allSample ? `All ${items.length} are test templates until PSL supplies its own.` : banner}</Callout>}
            {notice && <OutcomeNotice notice={notice} />}
            <ul className="setup-cards">
              {items.map((row) => (
                <li key={row.id} className="setup-card">
                  {name(row)}
                  {badge(row)}
                  {meta(row)}
                  {download(row)}
                  {uploadButton(row, false)}
                  {panelFor(row)}
                </li>
              ))}
            </ul>
            <ShowMore solo {...paging} />
            <PagingNotes notes={notes} />
          </>
        )}
      </div>
    </>
  );
}

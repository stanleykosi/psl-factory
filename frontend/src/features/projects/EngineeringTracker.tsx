'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { call, csrfHeader, liveApi } from '@/api/client';
import type { paths } from '@/api/live-schema';
import { Button, Panel, TextField } from '@/components';

const route = '/api/v1/projects/{case_id}/engineering';
type Resource = paths[typeof route];
type Data = Resource['get']['responses'][200]['content']['application/json'];
type Command = Resource['post']['requestBody']['content']['application/json'];

export function EngineeringTracker({ caseId, initialSearch = '' }: { caseId: string; initialSearch?: string }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [key, setKey] = useState('');
  const [search, setSearch] = useState(initialSearch);
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setError('');
      void call(liveApi.GET(route, { params: { path: { case_id: caseId }, query: { q: search, page } }, signal: controller.signal }))
        .then((value) => { if (!controller.signal.aborted) setData(value); })
        .catch((problem: Error) => { if (!controller.signal.aborted) { setData(null); setError(problem.message); } });
    }, 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [caseId, page, search, refresh]);

  async function change(body: Command) {
    setBusy(true);
    setError('');
    try {
      await call(liveApi.POST(route, { params: { path: { case_id: caseId }, ...csrfHeader }, body }));
      setKey('');
      setPage(1);
      setRefresh((n) => n + 1);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'The Jira link could not be changed.');
    } finally { setBusy(false); }
  }
  return (
    <main className="projects__page" id="main">
      <Link href={'/projects/' + encodeURIComponent(caseId)}>Back to project</Link>
      <h1>Engineering work</h1>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">Loading project…</p>}
      {data && <>
        <h2>{data.title}</h2>
        {data.can_link && <Panel>
          <h3>Link a Jira project</h3>
          {data.configured ? <form onSubmit={(event) => { event.preventDefault(); if (key.trim() && !busy) void change({ action: 'link', project: key.trim(), revision: data.revision }); }}>
            <TextField label="Jira project key or ID" value={key} maxLength={60} onChange={(event) => setKey(event.target.value)} />
            <Button kind="primary" disabled={busy || !key.trim()} type="submit">Link project</Button>
          </form> : <p>The administrator needs to connect Jira for this organisation.</p>}
        </Panel>}
        {data.links.length === 0 ? <p>No Jira project linked yet.</p> : <>
          <h3>Linked Jira projects</h3>
          <ul>{data.links.map((link) => <li key={link.id}>
            {link.name} {link.key} · {link.state} · Last successful check {link.last_success ? new Date(link.last_success).toLocaleString('en-GB') : 'pending'}
            {data.can_link && link.key && <Button kind="secondary" disabled={busy} onClick={() => void change({ action: 'unlink', link_id: link.id, revision: data.revision })}>Unlink {link.key}</Button>}
          </li>)}</ul>
          <p>Figures available for {data.links.filter((link) => link.last_success).length} of {data.links.length} linked {data.links.length === 1 ? 'project' : 'projects'}.</p>
          {data.total !== null && <>
            <p>{data.total} visible {data.total === 1 ? 'issue' : 'issues'} · {data.to_do} to do · {data.in_progress} in progress · {data.done} done{data.other ? ' · ' + data.other + ' in other statuses' : ''}</p>
            {data.attention && <section>
              <h3>Issues needing attention</h3>
              <p>{data.attention.overdue} open and past due · {data.attention.unassigned_open} open without an owner</p>
              <p>{data.attention.by_type.map((type) => type.name + ' (' + type.count + ')').join(' · ')}</p>
            </section>}
            <h3>Work by assignee</h3>
            <ul>{data.people.map((person, i) => <li key={i}>{person.name ?? 'Unassigned'} · {person.total} assigned · {person.done} done</li>)}</ul>
            <TextField label="Find issues by person, issue key, status or words" maxLength={120} value={search} onChange={(event) => { setPage(1); setSearch(event.target.value); }} />
            <p>{data.matching} matching {data.matching === 1 ? 'issue' : 'issues'}</p>
            <ul>{data.items.map((issue, i) => <li key={i}><strong>{issue.reference} · {issue.description}</strong><br />{[issue.issue_type, issue.status, issue.owner ?? 'Unassigned', issue.priority, issue.due ? 'Due ' + issue.due : null].filter(Boolean).join(' · ')}</li>)}</ul>
            {page > 1 && <Button kind="secondary" onClick={() => setPage(page - 1)}>Previous</Button>}
            {data.more && <Button kind="secondary" onClick={() => setPage(page + 1)}>Next</Button>}
          </>}
          <Button kind="secondary" onClick={() => setRefresh((n) => n + 1)}>Refresh view</Button>
        </>}
      </>}
    </main>
  );
}

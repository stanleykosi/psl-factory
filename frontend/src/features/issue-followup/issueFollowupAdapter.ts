// F-111: the issue follow-up panel (key 'issue-followup', line pmo-issues/v1). F-111B adds its writes (owner update, owner reply, set
// an owner, message the owner), described in issueFollowupCommands.ts and drawn by IssueFollowupActions. Refresh, restart and
// raising an escalation are not offered (no read says when they are allowed; SCR-50).
import { call, liveApi } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import { registerLineAdapter, readPanel, type LineAdapter } from '@/features/workspace/adapter';

import { IssueFollowupActions } from './IssueFollowupActions';
import { issueFollowupCommands } from './issueFollowupCommands';
import { type Followup, type IssueDetail, type IssueMessages, type Readback } from './model';

const WORK_ID = /^\/api\/v1\/work\/(\d+)\/issue-followup$/;

/** The work id in the panel route, or null when the route is not an issue follow-up route (never 0 or NaN). */
function workIdOf(url: string): number | null {
  const match = WORK_ID.exec(url);
  return match ? Number.parseInt(match[1], 10) : null;
}

/** A read that failed on its own keeps the rest of the page; a lost session or record replaces the page (rethrown). */
async function alone<T>(read: Promise<T>): Promise<T | { error: ApiError }> {
  try {
    return await read;
  } catch (error) {
    const e = error instanceof ApiError ? error : networkError();
    if (e.kind === 'unauthenticated' || e.kind === 'not_found') throw e;
    return { error: e };
  }
}

/** The follow-up read, then the issue detail and the messages together. The case id is the work item's own `case_id`. */
async function read(ref: { key: string; url: string }): Promise<Readback> {
  const workId = workIdOf(ref.url);
  if (workId === null) throw new Error('Not an issue follow-up route.');
  const [followup, work] = await Promise.all([
    readPanel<Followup>(ref),
    call(liveApi.GET('/api/v1/work/{work_id}', { params: { path: { work_id: workId } } })),
  ]);
  const path = { case_id: work.case_id, issue_id: followup.issue.id };
  const [detail, messages] = await Promise.all([
    alone<IssueDetail>(call(liveApi.GET('/api/v1/projects/{case_id}/issues/{issue_id}', { params: { path } })) as Promise<IssueDetail>),
    alone<IssueMessages>(call(liveApi.GET('/api/v1/projects/{case_id}/issues/{issue_id}/messages', { params: { path } })) as Promise<IssueMessages>),
  ]);
  return { followup, workState: work.state, detail, messages };
}

export const issueFollowupAdapter: LineAdapter<Readback> = {
  key: 'issue-followup',
  read,
  // the issue's records sit behind the station page's Reference link (IssueStations)
  sections: () => [],
  commands: (readback, ctx) => issueFollowupCommands(readback, ctx),
  Actions: IssueFollowupActions,
};

registerLineAdapter(issueFollowupAdapter as LineAdapter);

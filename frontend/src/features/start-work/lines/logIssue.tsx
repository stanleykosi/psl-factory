'use client';

// "Log an issue" (8 Dec 2026): one action records the issue in the project's register and starts its Issues follow-up.
// From Start work the project is chosen first, then the same drawer the project's Issues tab opens.
import { useState } from 'react';

import { RecordIssueDrawer } from '@/features/projects/RecordIssueDrawer';

import { DrawerFrame } from '../DrawerFrame';
import { ProjectPicker } from '../ProjectPicker';
import type { Project } from '../types';
import type { OwnLine, OwnLineProps } from './index';

export const LOG_ISSUE_KEY = 'pmo-issues/v1';

function LogIssueDrawer({ onClose, pathname }: OwnLineProps) {
  const [project, setProject] = useState<Project | null>(null);
  if (project) return <RecordIssueDrawer caseId={project.case_id} reloadList={async () => undefined} onClose={onClose} pathname={pathname} />;
  return (
    <DrawerFrame eyebrow="START WORK" title="Log an issue" onClose={onClose} focusKey="log-issue-project">
      <div className="sw-stack">
        <ProjectPicker lineKey={LOG_ISSUE_KEY} value={null} onChange={setProject} disabled={false} error={undefined} />
      </div>
    </DrawerFrame>
  );
}

export const logIssue: OwnLine = {
  key: LOG_ISSUE_KEY,
  ownsSubmit: true,
  startLabel: 'Log issue',
  drawerTitle: 'Log an issue',
  Own: LogIssueDrawer,
};

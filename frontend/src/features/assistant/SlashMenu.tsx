'use client';

// Quick-command slash menu (`/` in composer): fuzzy-filters common PMO (Tola) and Finance (Chidi)
// actions and populates the composer in plain English so the user can review or press Enter to send.
import { useEffect, useMemo, useState } from 'react';

import { Button } from '@/components';

import type { AgentName } from './types';

export type SlashCommand = {
  command: string;
  label: string;
  hint: string;
  prompt: string;
};

export const SLASH_COMMANDS: Record<AgentName, SlashCommand[]> = {
  tola: [
    { command: '/work', label: 'My PMO queue', hint: 'See your priorities, pending bids, waits, and blocked items', prompt: 'What do I have left to do?' },
    { command: '/digest', label: 'Portfolio executive digest', hint: 'Cross-project summary of active work, overdue items, issues & escalations', prompt: 'Give me an executive portfolio digest across all active projects in my scope, highlighting overdue or blocked work, open escalations, high-severity issues, and priority next steps.' },
    { command: '/migrate', label: 'Migrate a project', hint: 'Upload raw project files so Tola classifies them into native factory slots (PMO Lead)', prompt: 'I want to migrate an existing project into PSL Factory. Tell me what files to attach and classify them for me.' },
    { command: '/start', label: 'Startable processes', hint: 'List every PMO process you are authorised to start from chat', prompt: 'What PMO processes can I start from here?' },
    { command: '/resume', label: 'Resume active work', hint: 'Pick up and inspect an in-progress PMO work item', prompt: 'Show my active work' },
    { command: '/bid', label: 'Log a received bid', hint: 'Start received bid / RFP intake in a new project workspace', prompt: 'Log a received bid' },
    { command: '/costing', label: 'Start costing', hint: 'Open commercial costing and proposal preparation', prompt: 'Start costing' },
    { command: '/engagement', label: 'Log an engagement', hint: 'Onboard a direct client engagement without a bid', prompt: 'Log an engagement' },
    { command: '/planning', label: 'Start planning', hint: 'Open project planning baseline and schedule setup', prompt: 'Start planning' },
    { command: '/issue', label: 'Log an issue', hint: 'Record a project issue, blocker, or defect', prompt: 'Log an issue' },
    { command: '/change', label: 'Request a change', hint: 'Register a formal scope or timeline change request', prompt: 'Request a change' },
    { command: '/emergency', label: 'Log an emergency fix', hint: 'Track an urgent production incident or hotfix', prompt: 'Log an emergency fix' },
    { command: '/escalation', label: 'Raise an escalation', hint: 'Escalate a blocked issue for leadership decision', prompt: 'Raise an escalation' },
    { command: '/minutes', label: 'Draft meeting minutes', hint: 'Record formal meeting minutes and action handoffs', prompt: 'Draft meeting minutes' },
    { command: '/weekly', label: 'Weekly client report', hint: 'Prepare a weekly client status update deck', prompt: 'Start a weekly client report' },
    { command: '/leadership', label: 'Leadership report', hint: 'Prepare a Tuesday or monthly executive PMO report', prompt: 'Prepare a leadership report' },
    { command: '/release', label: 'Check release readiness', hint: 'Run go-live and delivery readiness gate checks', prompt: 'Check release readiness' },
    { command: '/milestone', label: 'Complete a milestone', hint: 'Record verified milestone completion on a project', prompt: 'Complete a milestone' },
    { command: '/closure', label: 'Start project closure', hint: 'Open final project closure and archive checks', prompt: 'Start project closure' },
  ],
  chidi: [
    { command: '/close', label: 'Month-end close checklist', hint: 'Check all 4 monthly reports (Accounts, BU, Receivables, Forecast) & list missing inputs', prompt: 'Show a month-end close readiness checklist for the current month across Management Accounts, Business Unit Financials, Receivables, and Cash Forecast in a table, listing what is ready and what inputs are still missing.' },
    { command: '/work', label: 'My Finance queue', hint: 'See your pending approvals, waits, exceptions, and report gaps', prompt: 'What do I have left to do?' },
    { command: '/books', label: 'Accounting summary', hint: 'Live Profit & Loss, Balance Sheet, Cash Flow, and ageing from the books', prompt: 'Show accounting summary' },
    { command: '/pnl', label: 'Profit & Loss', hint: 'Income statement revenue, costs, and net result for the period', prompt: 'Show Profit and Loss' },
    { command: '/bs', label: 'Balance Sheet', hint: 'Assets, liabilities, and equity balances as at period end', prompt: 'Show Balance Sheet' },
    { command: '/report', label: 'Generate a report', hint: 'Build Management Accounts, Business Unit, Receivables, or Cash Forecast', prompt: 'Generate a report' },
    { command: '/bu', label: 'Business unit report', hint: '4-unit Business Unit financials (BaaS, SaaS, IT Service, Core Banking)', prompt: 'Generate business unit financials' },
    { command: '/rules', label: 'Finance rules & splits', hint: 'Inspect mapped accounts, BU split percentages, and Staff Cost switch', prompt: 'What are PSL’s current Finance rules and Business Unit splits?' },
    { command: '/invoices', label: 'Show my invoices', hint: 'Issued invoice balances, verified receipts, and ready-to-bill stages', prompt: 'Show my invoices' },
    { command: '/bill', label: 'What can we invoice?', hint: 'Check signed milestones and accepted usage ready for billing', prompt: 'What can we invoice now?' },
    { command: '/start', label: 'Startable Finance work', hint: 'List every Finance workflow you can start from chat', prompt: 'What can I start?' },
  ],
  zainab: [],
  ops: [
    { command: '/health', label: 'System health check', hint: 'Projects, staff roles, stuck jobs, failed turns, deliveries & integration status', prompt: 'Run a full system health check across the factory and summarise any issues in a table.' },
    { command: '/audit', label: 'Recent audit trail', hint: 'Search immutable Audit logs across the organisation and all projects', prompt: 'Show the recent audit trail across the organisation for the last 7 days in a table.' },
    { command: '/stuck', label: 'Stuck & held work', hint: 'Inspect held background jobs, stuck assistant turns, and waiting work items', prompt: 'Check for any stuck assistant turns, held background jobs, held agent jobs, or waiting work items.' },
    { command: '/access', label: 'Debug permissions & roles', hint: 'Inspect active staff memberships, tenant authority, and project access', prompt: 'Show the active staff roster, roles, and permissions across the organisation.' },
    { command: '/policies', label: 'Audit organisation policies', hint: 'List active, draft, or missing policy configurations on PSL · Organisation', prompt: 'Audit the active and draft policy configurations on PSL · Organisation.' },
    { command: '/docs', label: 'Domain documents & migrations', hint: 'Review all Lead-promoted Finance/PMO documents and migrated projects', prompt: 'List all Lead-promoted Finance and PMO domain documents and recently migrated projects.' },
  ],
};

export function matchSlashCommands(agent: AgentName, value: string): SlashCommand[] {
  if (!value.startsWith('/') || value.includes('\n')) return [];
  const query = value.slice(1).trim().toLowerCase();
  const list = SLASH_COMMANDS[agent] ?? [];
  if (!query) return list;
  const scored: { item: SlashCommand; rank: number }[] = [];
  for (const item of list) {
    const cmd = item.command.slice(1);
    if (cmd.startsWith(query)) scored.push({ item, rank: 0 });
    else if (cmd.includes(query)) scored.push({ item, rank: 1 });
    else if (item.label.toLowerCase().includes(query) || item.hint.toLowerCase().includes(query)) scored.push({ item, rank: 2 });
  }
  return scored.sort((a, b) => a.rank - b.rank).map((entry) => entry.item);
}

export function SlashMenu({ agent, value, inputRef, onPick, onDismiss }: {
  agent: AgentName;
  value: string;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
  onPick: (prompt: string) => void;
  onDismiss: () => void;
}) {
  const items = useMemo(() => matchSlashCommands(agent, value), [agent, value]);
  const [selection, setSelection] = useState<{ query: string; index: number }>({ query: value, index: 0 });
  const active = selection.query === value ? selection.index : 0;
  const clamped = items.length ? Math.min(active, items.length - 1) : 0;

  useEffect(() => {
    const field = inputRef.current;
    if (!field || items.length === 0) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        setSelection({ query: value, index: (clamped + 1) % items.length });
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setSelection({ query: value, index: (clamped - 1 + items.length) % items.length });
      } else if (event.key === 'Tab' || (event.key === 'Enter' && !event.shiftKey)) {
        const chosen = items[clamped];
        if (!chosen) return;
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
        onPick(chosen.prompt.trim());
      } else if (event.key === 'Escape') {
        event.preventDefault();
        onDismiss();
      }
    }
    field.addEventListener('keydown', onKeyDown, true);
    return () => field.removeEventListener('keydown', onKeyDown, true);
  }, [inputRef, items, clamped, value, onPick, onDismiss]);

  if (items.length === 0) return null;

  const agentTitle = agent === 'tola' ? 'Tola · PMO commands' : agent === 'chidi' ? 'Chidi · Finance commands' : agent === 'ops' ? 'Ops · Admin commands' : 'Commands';

  return (
    <div className="as-slash" role="listbox" aria-label="Quick commands">
      <div className="as-slash__head">
        <span className="as-slash__title">{agentTitle}</span>
        <span className="as-slash__keys">
          <kbd>↑↓</kbd> navigate · <kbd>Enter</kbd> select · <kbd>Esc</kbd> close
        </span>
      </div>
      <div className="as-slash__list">
        {items.map((item, index) => (
          <Button
            key={item.command}
            kind="bare"
            role="option"
            aria-selected={index === clamped}
            className={index === clamped ? 'as-slash__item as-slash__item--active' : 'as-slash__item'}
            onMouseEnter={() => setSelection({ query: value, index })}
            onMouseDown={(event) => {
              event.preventDefault();
              onPick(item.prompt);
            }}
          >
            <span className="as-slash__cmd">{item.command}</span>
            <span className="as-slash__copy">
              <span className="as-slash__label">{item.label}</span>
              <span className="as-slash__hint">{item.hint}</span>
            </span>
          </Button>
        ))}
      </div>
    </div>
  );
}

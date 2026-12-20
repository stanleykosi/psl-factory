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
    { command: '/work', label: 'My PMO queue', hint: 'Priorities, bids & blocked items', prompt: 'What do I have left to do?' },
    { command: '/start', label: 'Startable processes', hint: 'List all PMO processes you can start', prompt: 'What PMO processes can I start from here?' },
    { command: '/resume', label: 'Resume active work', hint: 'Pick up an active PMO work item', prompt: 'Show my active work' },
    { command: '/bid', label: 'Log a received bid', hint: 'Start received bid intake', prompt: 'Log a received bid' },
    { command: '/migrate', label: 'Migrate a project', hint: 'Upload & classify raw project files (PMO Lead)', prompt: 'I want to migrate an existing project into PSL Factory. Tell me what files to attach and classify them for me.' },
    { command: '/costing', label: 'Start costing', hint: 'Commercial costing & proposal', prompt: 'Start costing' },
    { command: '/engagement', label: 'Log an engagement', hint: 'Onboard a direct client engagement', prompt: 'Log an engagement' },
    { command: '/planning', label: 'Start planning', hint: 'Open project planning baseline', prompt: 'Start planning' },
    { command: '/issue', label: 'Log an issue', hint: 'Record a project issue or defect', prompt: 'Log an issue' },
    { command: '/change', label: 'Request a change', hint: 'Register a formal scope change', prompt: 'Request a change' },
    { command: '/emergency', label: 'Log an emergency fix', hint: 'Urgent production incident or hotfix', prompt: 'Log an emergency fix' },
    { command: '/escalation', label: 'Raise an escalation', hint: 'Escalate a blocked issue for decision', prompt: 'Raise an escalation' },
    { command: '/minutes', label: 'Draft meeting minutes', hint: 'Formal minutes & action handoff', prompt: 'Draft meeting minutes' },
    { command: '/weekly', label: 'Weekly client report', hint: 'Start a weekly client status update', prompt: 'Start a weekly client report' },
    { command: '/leadership', label: 'Leadership report', hint: 'Tuesday or monthly executive report', prompt: 'Prepare a leadership report' },
    { command: '/release', label: 'Check release readiness', hint: 'Go-live & delivery readiness gates', prompt: 'Check release readiness' },
    { command: '/milestone', label: 'Complete a milestone', hint: 'Record milestone completion', prompt: 'Complete a milestone' },
    { command: '/closure', label: 'Start project closure', hint: 'Open project closure checks', prompt: 'Start project closure' },
  ],
  chidi: [
    { command: '/work', label: 'My Finance queue', hint: 'Priorities, approvals & report gaps', prompt: 'What do I have left to do?' },
    { command: '/books', label: 'Accounting summary', hint: 'Live P&L, Balance Sheet & Cash Flow', prompt: 'Show accounting summary' },
    { command: '/pnl', label: 'Profit & Loss', hint: 'Income statement from the books', prompt: 'Show Profit and Loss' },
    { command: '/bs', label: 'Balance Sheet', hint: 'Assets, liabilities & equity', prompt: 'Show Balance Sheet' },
    { command: '/report', label: 'Generate a report', hint: 'Management accounts, BU, Receivables or Forecast', prompt: 'Generate a report' },
    { command: '/bu', label: 'Business unit report', hint: '4-unit Business Unit financials', prompt: 'Generate business unit financials' },
    { command: '/rules', label: 'Finance rules & splits', hint: 'Mapped accounts & BU split percentages', prompt: 'What are PSL’s current Finance rules and Business Unit splits?' },
    { command: '/invoices', label: 'Show my invoices', hint: 'Balances, receipts & ready-to-bill', prompt: 'Show my invoices' },
    { command: '/bill', label: 'What can we invoice?', hint: 'Signed milestones & accepted usage', prompt: 'What can we invoice now?' },
    { command: '/start', label: 'Startable Finance work', hint: 'List Finance workflows you can start', prompt: 'What can I start?' },
  ],
  zainab: [],
};

export function matchSlashCommands(agent: AgentName, value: string): SlashCommand[] {
  if (!value.startsWith('/') || value.includes('\n')) return [];
  const query = value.slice(1).trim().toLowerCase();
  const list = SLASH_COMMANDS[agent] ?? [];
  if (!query) return list.slice(0, 8);
  const scored: { item: SlashCommand; rank: number }[] = [];
  for (const item of list) {
    const cmd = item.command.slice(1);
    if (cmd.startsWith(query)) scored.push({ item, rank: 0 });
    else if (cmd.includes(query)) scored.push({ item, rank: 1 });
    else if (item.label.toLowerCase().includes(query) || item.hint.toLowerCase().includes(query)) scored.push({ item, rank: 2 });
  }
  return scored.sort((a, b) => a.rank - b.rank).map((entry) => entry.item).slice(0, 8);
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

  return (
    <div className="as-slash" role="listbox" aria-label="Quick commands">
      <div className="as-slash__head">Quick commands · press Enter or click to fill</div>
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
          <span className="as-slash__label">{item.label}</span>
          <span className="as-slash__hint">{item.hint}</span>
        </Button>
      ))}
    </div>
  );
}

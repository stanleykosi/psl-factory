import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

it('removes every protected root from print layout while checking the session', () => {
  const css = readFileSync('src/styles/shell.css', 'utf8');
  expect(css).toMatch(/@media print\s*\{\s*body\.shell-check-session > :not\(\.shell-session-check\)\s*\{\s*display: none !important/);
  for (const file of ['finance/invoice-document/invoice-document', 'workspace/weekly-stations', 'escalation/escalation', 'minutes/minutes', 'leadership-report/leadership']) {
    const style = readFileSync(`src/features/${file}.css`, 'utf8');
    const print = style.split('@media print').at(-1)!.split('\n}')[0];
    const visible = print.split('\n').find((line) => line.includes('visibility: visible'))!;
    for (const selector of visible.split('{')[0].split(',')) expect(selector).toContain('body:not(.shell-check-session)');
  }
});

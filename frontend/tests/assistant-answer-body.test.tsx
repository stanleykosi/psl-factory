// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { AnswerBody } from '@/features/assistant/AnswerBody';

afterEach(cleanup);

describe('AnswerBody formatting', () => {
  it('renders headings, inline code, blockquotes, rules, fenced blocks, and short-separator tables without executing HTML', () => {
    const text = [
      '## Summary',
      '### Key rule',
      'Use `salary_weighted` for **Other Staff Cost** and *check* `<script>alert(1)</script>`.',
      '',
      '> Note: Planning precedes signed SOW.',
      '',
      '---',
      '',
      '```',
      'Subject: Weekly Status',
      'Milestone 1 complete.',
      '```',
      '',
      '| Unit | Split |',
      '|--|--:|',
      '| BaaS | 50% |',
      '| Core Banking | 30% |',
    ].join('\n');

    const { container } = render(<AnswerBody text={text} title="PMO guide" />);
    expect(screen.getByRole('heading', { level: 2, name: 'Summary' })).toBeTruthy();
    expect(screen.getByRole('heading', { level: 3, name: 'Key rule' })).toBeTruthy();
    expect(container.querySelector('code.as-answer__code')?.textContent).toBe('salary_weighted');
    expect(container.querySelector('blockquote.as-answer__quote')?.textContent).toContain('Planning precedes signed SOW.');
    expect(container.querySelector('hr.as-answer__rule')).toBeTruthy();
    expect(container.querySelector('pre.as-answer__pre')?.textContent).toContain('Subject: Weekly Status');
    expect(screen.getByRole('table', { name: 'PMO guide · Table 1' })).toBeTruthy();
    expect(container.querySelector('script')).toBeNull();
  });
});

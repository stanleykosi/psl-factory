// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { matchSlashCommands, SlashMenu } from '@/features/assistant/SlashMenu';

afterEach(cleanup);

describe('Assistant / quick-command menu', () => {
  it('filters PMO and Finance slash commands by keyword', () => {
    expect(matchSlashCommands('tola', '/').length).toBeGreaterThan(4);
    expect(matchSlashCommands('tola', '/bid')[0]?.prompt).toBe('Log a received bid');
    expect(matchSlashCommands('chidi', '/books')[0]?.prompt).toBe('Show accounting summary');
    expect(matchSlashCommands('tola', 'hello')).toEqual([]);
  });

  it('fills the composer prompt when a command is clicked', () => {
    const onPick = vi.fn();
    const onDismiss = vi.fn();
    const ref = createRef<HTMLTextAreaElement>();
    render(<SlashMenu agent="tola" value="/iss" inputRef={ref} onPick={onPick} onDismiss={onDismiss} />);
    const option = screen.getByRole('option', { name: /\/issue/i });
    fireEvent.mouseDown(option);
    expect(onPick).toHaveBeenCalledWith('Log an issue');
  });
});

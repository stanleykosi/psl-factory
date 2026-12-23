// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { Reports } from '@/features/finance/reports/Reports';

const query = vi.hoisted(() => ({ value: '' }));
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(query.value), useRouter: () => ({}) }));
vi.mock('@/shell/AppShell', () => ({ useMe: () => ({ viewer_scope: 'viewer', positions: [] }) }));

it.each(['period=2026-13', 'period=2026-00', 'period=2026-1', 'report=-1', 'report=1e2', 'report=9007199254740992', 'case=bad-id'])(
  'rejects %s before opening the report workspace',
  (value) => {
    query.value = value;
    render(<Reports />);
    expect(screen.getByText(/This report link is invalid/)).toBeTruthy();
    expect(screen.queryByText(/Reading the selected month/)).toBeNull();
  },
);

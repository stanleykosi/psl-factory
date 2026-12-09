// 9 Dec 2026: the work page header says who a step is with; a step nobody has taken names the role the line gives, never "Unassigned".
import { describe, expect, it } from 'vitest';

import type { LiveTracking } from '@/api/types';
import { withWhom } from '@/features/work-item/live/LiveWorkItemView';

const tracking = (current: string | null) =>
  ({
    line: {
      stations: [
        { key: 'confirm', label: 'Confirm', role: 'the person who records meetings', agent: false, status: 'done' },
        { key: 'review', label: 'Review for the client', role: 'the PMO Lead', agent: false, status: 'current' },
      ],
      current_station: current,
      closed: false,
      next_step: { text: '', for_you: false, target: null, button: null },
    },
  }) as unknown as LiveTracking;

describe('withWhom', () => {
  it('names a person as given', () => {
    expect(withWhom('Ada Okafor', null)).toBe('With Ada Okafor');
  });
  it('names the current step’s role when nobody has taken it', () => {
    expect(withWhom('Unassigned', tracking('review'))).toBe('With the PMO Lead');
  });
  it('says so plainly when the line gives no role', () => {
    expect(withWhom('Unassigned', null)).toBe('Not assigned yet');
    expect(withWhom('Unassigned', tracking(null))).toBe('Not assigned yet');
  });
  it('a finished item is not "with" anyone', () => {
    expect(withWhom('No action required', null)).toBe('No action required');
  });
});

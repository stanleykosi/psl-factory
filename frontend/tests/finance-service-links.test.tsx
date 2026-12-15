// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ActivityForm } from '@/features/finance/reports/ActivityForm';
import type { Month, Options } from '@/features/finance/reports/service';
import { nextMonthUpdate } from '@/features/finance/reports/service';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));
afterEach(cleanup);
const noHub: Month['hub'] = { books:null, headline:null, changes:[], inputs:[], reports:[], ready:{ inputs:0, reports:0 }, setting:'finance-month-hub/v1' };

it('refreshes pending Finance checks, backs off while waiting for inputs, and stops on failure or completion',()=>{
  const board: Month = { reports:[],recent:[],checks:[],activity:[],hub:noHub };
  const follow = (state:NonNullable<Month['preparations']>[number]['state']) =>
    nextMonthUpdate({...board,preparations:[{kind:'accounts',revision:1,state}]});
  expect(follow('queued')).toBe(3000);
  expect(follow('running')).toBe(3000);
  expect(follow('waiting')).toBe(15000);
  expect(follow('failed')).toBeUndefined();
  expect(nextMonthUpdate(board)).toBeUndefined();
});

const options:Options = { finance:[], tracking:[], drivers:[{ unit:'BaaS', services:['Verification'] }] };
const activity:Month['activity'][number] = {
  id:1, day:'2026-01-03', unit:'BaaS', service:'Verification', reference:'ACT-1', customer:'Example',
  quantity:'10', rate:'4', amount:'40', evidence:'Price list', state:'accepted', reason:'Checked', can_review:false,
};

function show(entry:Month['activity'][number]) {
  const board:Month = { reports:[], recent:[], checks:[], activity:[entry], hub:noHub };
  render(<ActivityForm data={options} board={board} scope="sample" period="2026-01" reload={vi.fn()} />);
}

it('keeps evidence secondary and explains where an accepted fee belongs',()=>{
  show(activity);
  expect(screen.getByRole('heading',{name:'Service evidence'})).toBeTruthy();
  expect(screen.queryByText(/Link ACT-1/)).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Open Verification'}));
  expect(screen.getByText(/Link ACT-1 on the sales record/).textContent).toContain('Finance classification reference');
  expect(screen.queryByText('Accept fee')).toBeNull();
});

it('shows pending reviews and blocks accepting an unpriced fee',()=>{
  show({...activity, state:'pending', can_review:true, reason:'', rate:null, amount:null});
  expect(screen.getByRole('heading',{name:/1 awaiting your review/})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open Verification'}));
  expect(screen.getByText(/A price is missing/)).toBeTruthy();
  expect((screen.getByRole('button',{name:'Accept fee'}) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button',{name:'Return for correction'}) as HTMLButtonElement).disabled).toBe(false);
});

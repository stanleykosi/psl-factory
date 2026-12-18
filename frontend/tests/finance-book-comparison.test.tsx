// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { BookComparison } from '@/features/finance/reports/ReportReader';
import type { Report } from '@/features/finance/reports/service';

afterEach(cleanup);

const ledger:Report['figures'][number]={
  key:'ledger',basis:'generated',label:'Ledger control',source:'SUMMARY!B169',section:'Ledger',
  amount:'650.00',gap:'',support:'',trace:['Two amounts repeat. Check the bill references.', 'Restricted secondary reference'],
};
const view:Pick<Report,'kind'|'sheets'|'figures'>={kind:'receivables',sheets:['Book comparison'],figures:[ledger]};

it('shows the scoped movement guidance even if the closing balance agrees',()=>{
  render(<BookComparison row={view} />);
  const check=screen.getByText(/Invoice and payment checks/).closest('.psl-callout')!;
  expect(check.textContent).toContain('Two amounts repeat');
  expect(check.textContent).not.toContain('Restricted secondary reference');
  expect(screen.queryByRole('button')).toBeNull();
});

it('leaves legacy and unrelated reports alone, even if a tab has the same name',()=>{
  const {container,rerender}=render(<BookComparison row={{...view,sheets:['GL']}} />);
  expect(container.childElementCount).toBe(0);
  rerender(<BookComparison row={{...view,figures:[{...ledger,source:'GL!D220'}]}} />);
  expect(container.childElementCount).toBe(0);
  rerender(<BookComparison row={{...view,kind:'forecast'}} />);
  expect(container.childElementCount).toBe(0);
});

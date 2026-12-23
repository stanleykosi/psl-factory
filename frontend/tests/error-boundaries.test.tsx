import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';

import RootError from '@/app/error';
import GlobalError from '@/app/global-error';

it('both boundaries ask staff to check the record before repeating an action', () => {
  for (const Boundary of [RootError, GlobalError]) {
    const html = renderToStaticMarkup(<Boundary error={new Error('private detail')} reset={vi.fn()} />);
    expect(html).toContain('We couldn’t display this page. Check the latest record before repeating an action.');
    expect(html).not.toMatch(/nothing was changed|private detail/i);
  }
});

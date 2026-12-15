// Helpers for the design system's pickers in tests: they open a field the way a person does and choose from its panel.
import { fireEvent, screen, within } from '@testing-library/react';

const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

const opener = (label: string | RegExp) => screen.getByRole('button', { name: typeof label === 'string' ? new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) : label });

/** Moves the calendar in `panel` to the month of `iso`, by its previous and next buttons. */
function showMonth(panel: HTMLElement, iso: string) {
  const [y, m] = iso.split('-').map(Number);
  for (let guard = 0; guard < 240; guard += 1) {
    const [name, year] = within(panel).getAllByRole('grid')[0].getAttribute('aria-label')!.split(' ');
    const from = Number(year) * 12 + MONTH_NAMES.indexOf(name);
    const to = y * 12 + (m - 1);
    if (from === to) return;
    fireEvent.click(within(panel).getByRole('button', { name: from < to ? 'Next month' : 'Previous month' }));
  }
  throw new Error(`No calendar month for ${iso}`);
}

/** Chooses "2026-11-25T11:00" in a DateField with a time: the day, the hour, the minute, then Done. */
export function pickDateTime(label: string | RegExp, value: string) {
  fireEvent.click(opener(label));
  const panel = screen.getByRole('dialog', { name: 'Choose a date and time' });
  const [date, time] = value.split('T');
  showMonth(panel, date);
  fireEvent.click(panel.querySelector(`[data-iso="${date}"]`)!);
  fireEvent.click(within(panel).getByRole('option', { name: `Hour ${time.slice(0, 2)}` }));
  fireEvent.click(within(panel).getByRole('option', { name: `Minute ${time.slice(3, 5)}` }));
  fireEvent.click(within(panel).getByRole('button', { name: 'Done' }));
}

/** Chooses a day ("2026-12-01") in a DateField from its calendar. */
export function pickDate(label: string | RegExp, iso: string) {
  fireEvent.change(screen.getByRole('textbox', { name: label }), { target: { value: iso } });
}

/** Chooses a month ("2026-04") in a MonthField from its panel. */
export function pickMonth(label: string | RegExp, month: string) {
  fireEvent.click(opener(label));
  const panel = screen.getByRole('dialog', { name: 'Choose a month' });
  const year = Number(month.slice(0, 4));
  for (let guard = 0; guard < 240; guard += 1) {
    const shown = Number(within(panel).getByText(/^\d{4}$/).textContent);
    if (shown === year) break;
    fireEvent.click(within(panel).getByRole('button', { name: shown < year ? 'Next year' : 'Previous year' }));
  }
  fireEvent.click(panel.querySelector(`[data-month="${month}"]`)!);
}

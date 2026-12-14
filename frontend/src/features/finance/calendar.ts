// The business day used by the Finance services, even for staff working abroad.
const businessDay = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Africa/Lagos' });

export function today(at = new Date()): string {
  return businessDay.format(at);
}

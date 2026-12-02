import type { CalendarInfo } from '../api/core';

export const calendarAccount = (calendar: CalendarInfo) =>
  calendar.source === 'google' ? `${calendar.account} (Google Calendar)`
    : calendar.source === 'native' ? `${calendar.account ? `${calendar.account} · ` : ''}macOS` : calendar.account;

export const calendarOption = (calendar: CalendarInfo) => ({
  value: calendar.id,
  label: [calendar.title, calendarAccount(calendar)].filter(Boolean).join(' · '),
});

/** undefined requires a new choice, whereas null explicitly selects the system's default calendar. */
export function calendarDestination(id: string, options: CalendarInfo[], nativeDefault: boolean): string | null | undefined {
  if (!id) return nativeDefault ? null : undefined;
  return options.some(calendar => calendar.id === id) ? id : undefined;
}

import { request } from './client';

export type GoogleCalendarAccount = {
  id: string;
  label: string;
  clientId: string;
  state: 'connected' | 'reconnect' | 'unavailable';
};

export type GoogleCalendarFlow = {
  id: string;
  state: 'waiting' | 'connected' | 'denied' | 'expired' | 'error';
  message: string | null;
};

const resource = '/core/calendar/google';
export const getGoogleCalendarAccounts = () => request<{ accounts: GoogleCalendarAccount[] }>(`${resource}/accounts`);
export const connectGoogleCalendar = (change: { accountId?: string; label: string; clientId: string; clientSecret: string | null }) =>
  request<GoogleCalendarFlow>(`${resource}/connect`, change);
export const getGoogleCalendarFlow = (id: string) => request<GoogleCalendarFlow>(`${resource}/connect/${encodeURIComponent(id)}`);
export const forgetGoogleCalendar = (id: string) => request<{ ok: true }>(`${resource}/accounts/${encodeURIComponent(id)}/forget`, {});

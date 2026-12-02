import assert from 'node:assert/strict';
import { test } from 'node:test';
import { saveAlertsWatchSettings } from '../api/central-alerts';

test('guardar los ajustes usa PUT y envía solo lo cambiado', async () => {
  const calls: { url: string; method: string; body: unknown }[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify({ enabled: true }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }) as typeof fetch;
  await saveAlertsWatchSettings({ enabled: true });
  assert.deepEqual(calls.map(c => `${c.method} ${c.url}`), ['PUT /api/core/central/alerts-watch/settings']);
  assert.deepEqual(calls[0].body, { enabled: true });
});

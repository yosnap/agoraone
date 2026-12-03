import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approveAlert, saveAlertsWatchSettings } from '../api/central-alerts';
import { launchOptions, minutesOptions } from './settings-alertas-central';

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

test('aprobar desde la pantalla envía la huella del encargo que se vio', async () => {
  const calls: { url: string; method: string; body: unknown }[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify({ bot: 'Webs', state: 'sent' }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }) as typeof fetch;
  await approveAlert('web-1', 'huella-vista');
  assert.equal(calls[0].url, '/api/core/central/alerts-watch/web-1/approve');
  assert.deepEqual(calls[0].body, { fingerprint: 'huella-vista' });
});

test('el selector de intervalo incluye el valor guardado aunque no sea de la lista', () => {
  assert.deepEqual(minutesOptions(10).map(o => o.value), ['2', '5', '10', '15', '30']);
  const odd = minutesOptions(45).map(o => o.value);
  assert.ok(odd.includes('45') && odd.length === 6);
});

test('encender la regla de alertas críticas de Central envía solo esa regla y el modo', async () => {
  const calls: { url: string; method: string; body: unknown }[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify({ central_alerts: { on: true, mode: 'call' } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }) as typeof fetch;
  const { putCallsSettings } = await import('../api/core');
  await putCallsSettings({ central_alerts: { on: true, mode: 'call' } });
  assert.equal(calls[0].method, 'PUT');
  assert.deepEqual(calls[0].body, { central_alerts: { on: true, mode: 'call' } });
});

test('el selector del agente ofrece Claude Code y Codex', () => {
  assert.deepEqual(launchOptions, [{ value: 'claude', label: 'Claude Code' }, { value: 'codex', label: 'Codex' }]);
});

test('el registro de Llamadas se pide por páginas', async () => {
  const urls: string[] = [];
  globalThis.fetch = (async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify({ rows: [], page: 2, pages: 3, total: 25 }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }) as typeof fetch;
  const { getCallsLog } = await import('../api/core');
  const found = await getCallsLog(2);
  assert.deepEqual(urls, ['/api/core/calls/log?page=2']);
  assert.equal(found.pages, 3);
});

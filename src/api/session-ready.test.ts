import test from 'node:test';
import assert from 'node:assert/strict';
import { getStatus, request, sessionReady } from './client';

test('la sesión solo queda lista con el token CSRF, y las lecturas siguientes lo envían', async () => {
  const original = globalThis.fetch;
  const hadWindow = 'window' in globalThis;
  const settled = () => Promise.race([sessionReady.then(() => true), new Promise(resolve => setTimeout(() => resolve(false), 20))]);
  const headers: Record<string, string>[] = [];
  let online = false;
  globalThis.fetch = (async (_url: string, init?: RequestInit) => {
    if (!online) throw new Error('sin conexión');
    headers.push({ ...(init?.headers as Record<string, string>) });
    return new Response(JSON.stringify({ state: 'ready', detail: '', csrf: 'token-de-prueba' }), { status: 200 });
  }) as typeof fetch;
  (globalThis as { window?: unknown }).window ??= { location: { hash: '', pathname: '/', search: '' } };
  try {
    await assert.rejects(getStatus());
    assert.equal(await settled(), false);
    online = true;
    await getStatus();
    assert.equal(await settled(), true);
    await request('/core/modules');
    assert.equal(headers.at(-1)?.['X-Agora-CSRF'], 'token-de-prueba');
  } finally {
    globalThis.fetch = original;
    if (!hadWindow) delete (globalThis as { window?: unknown }).window;
  }
});

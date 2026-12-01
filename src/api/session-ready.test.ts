import test from 'node:test';
import assert from 'node:assert/strict';
import { getStatus, sessionReady } from './client';

test('la sesión queda lista aunque el estado no responda', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = (async () => { throw new Error('sin conexión'); }) as typeof fetch;
  (globalThis as { window?: unknown }).window ??= { location: { hash: '', pathname: '/', search: '' } };
  try {
    await assert.rejects(getStatus());
    await sessionReady;
  } finally { globalThis.fetch = original; }
});

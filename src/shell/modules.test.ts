import test from 'node:test';
import assert from 'node:assert/strict';
import { loadModules } from './modules';
import type { ModulesState } from '../api/core';

test('los módulos no se piden hasta que la sesión tiene su token CSRF', async () => {
  let settle: () => void = () => undefined;
  const ready = new Promise<void>(resolve => { settle = resolve; });
  const state = { modules: {}, labels: {}, owners: { llamadas: 'agentring' } } as unknown as ModulesState;
  let asked = 0;
  const loading = loadModules(ready, async () => { asked += 1; return state; });
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(asked, 0, 'antes del token, /api/core respondería 403 y la lista se quedaría sin dueños');
  settle();
  assert.equal(await loading, state);
  assert.equal(asked, 1);
});

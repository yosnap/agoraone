import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import type { ReceiveStatus } from '../api/core';
import { ReceiveCallsView, receiveSwitchEnabled } from './agentring-receive';

const base: ReceiveStatus = { enabled: false, state: 'stopped', running: false, canEnable: true, message: null, otherServe: false, calls: [], install: '', module_on: true };
const noop = () => undefined;
const view = (status: ReceiveStatus | null, busy = false) =>
  renderToStaticMarkup(createElement(ReceiveCallsView, { status, busy, problem: '', onToggle: noop }));

test('sin clave de Gemini o sin conector el interruptor sale desactivado y dice por qué', () => {
  const blocked = { ...base, canEnable: false, message: 'Falta la clave de Gemini: añádela en Conectores › agentring.' };
  assert.equal(receiveSwitchEnabled(blocked, false), false);
  const html = view(blocked);
  assert.match(html, /role="switch"[^>]*disabled/);
  assert.match(html, /Falta la clave de Gemini/);
});

test('con todo listo se puede encender y apagar, salvo mientras trabaja', () => {
  assert.equal(receiveSwitchEnabled(base, false), true);
  assert.equal(receiveSwitchEnabled(base, true), false);
  assert.equal(receiveSwitchEnabled({ ...base, enabled: true, canEnable: false }, false), true, 'apagar siempre se puede');
  assert.equal(receiveSwitchEnabled({ ...base, module_on: false }, false), false);
  assert.equal(receiveSwitchEnabled(null, false), false);
});

test('muestra los cuatro estados', () => {
  assert.match(view(base), /Apagado/);
  assert.match(view({ ...base, enabled: true, state: 'starting' }), /Arrancando/);
  assert.match(view({ ...base, enabled: true, state: 'connected', running: true }), /Conectado/);
  assert.match(view({ ...base, enabled: true, state: 'error', message: 'agentring no se mantiene encendido.' }), /Con error[\s\S]*agentring no se mantiene encendido/);
});

test('avisa si otro serve usa la misma clave y lista las llamadas sin texto', () => {
  const html = view({ ...base, enabled: true, state: 'connected', otherServe: true,
    calls: [{ callId: 'c1', endedAt: '2026-12-01T10:00:00Z', durationSeconds: 42, endReason: 'completed' }] });
  assert.match(html, /Otro <code>agentring serve<\/code> usa la misma clave/);
  assert.match(html, /42 s · completed/);
});

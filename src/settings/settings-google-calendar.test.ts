import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import type { GoogleCalendarAccount } from '../api/calendar-google';
import { GoogleCalendarAccountRow } from './settings-google-calendar';

const noop = () => undefined;
const account: GoogleCalendarAccount = { id: 'cuenta-demo', label: 'Personal de prueba',
  clientId: 'demo.apps.googleusercontent.com', state: 'connected' };
const row = (confirming: boolean) => renderToStaticMarkup(createElement(GoogleCalendarAccountRow, {
  account, confirming, busy: false, onReconnect: noop, onAsk: noop, onConfirm: noop, onCancel: noop,
}));

test('la confirmación de olvidar sustituye las acciones de esa cuenta de Google', () => {
  const normal = row(false);
  assert.match(normal, /Volver a conectar[\s\S]*>Olvidar<\/span>/);
  assert.doesNotMatch(normal, /Olvidar cuenta|>Cancelar<\/span>/);

  const confirm = row(true);
  assert.match(confirm, /role="group" aria-label="Confirmar olvidar Personal de prueba"/);
  assert.match(confirm, /Sus eventos se conservan[\s\S]*Olvidar cuenta[\s\S]*Cancelar/);
  assert.doesNotMatch(confirm, /Volver a conectar|>Olvidar<\/span>/);
});

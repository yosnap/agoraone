import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { CallProposals, useCallProposals } from './call-proposals';

const noop = () => undefined;
const stateWith = (list: ReturnType<typeof useCallProposals>['list']) => ({ list, send: async () => undefined, dismiss: noop, add: noop, clear: noop });

test('la tarjeta enseña el texto exacto y los dos botones, sin enviar nada', () => {
  const html = renderToStaticMarkup(createElement(CallProposals, { state: stateWith([{ id: 'p1', state: 'open', proposal: { mode: 'message', text: 'Reunión a las 10:00 con Ana', reason: 'Recordatorio' } }]) }));
  assert.match(html, /Reunión a las 10:00 con Ana/);
  assert.match(html, /Enviar al móvil/);
  assert.match(html, /Llamarme ahora/);
  assert.match(html, /Nada sale hasta que pulses un botón/);
});

test('tras enviar o descartar desaparecen los botones', () => {
  const html = renderToStaticMarkup(createElement(CallProposals, { state: stateWith([{ id: 'p2', state: 'done', result: 'Aviso enviado al móvil.', proposal: { mode: 'call', text: 'Hola', reason: '' } }]) }));
  assert.match(html, /Aviso enviado al móvil/);
  assert.doesNotMatch(html, /Llamarme ahora/);
});

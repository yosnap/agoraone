import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { GeminiKeyView, geminiStateLabel } from './agentring-gemini';

const noop = () => undefined;
const view = (saved: boolean | null, value = '') => renderToStaticMarkup(createElement(GeminiKeyView,
  { saved, value, busy: false, problem: '', onChange: noop, onSave: noop, onForget: noop }));

test('la clave de Gemini solo muestra si está guardada o falta, nunca su valor', () => {
  assert.equal(geminiStateLabel(true), 'Guardada');
  assert.equal(geminiStateLabel(false), 'Falta');
  const saved = view(true);
  assert.match(saved, /Guardada/);
  assert.match(saved, /Olvidar/);
  assert.match(saved, /type="password"/);
  assert.match(saved, /el audio de las llamadas va a Google/);
  assert.doesNotMatch(saved, /value="[^"]+"/);
});

test('sin clave no hay Olvidar y Guardar espera a que se escriba algo', () => {
  const missing = view(false);
  assert.match(missing, /Falta/);
  assert.doesNotMatch(missing, /Olvidar/);
  assert.match(missing, /Guardar clave/);
  assert.match(view(false, 'una-clave'), /Guardar clave/);
});

import assert from 'node:assert/strict';
import test from 'node:test';
import { consultTargetsFor, lumaFormProblem } from './luma-name';

test('los topes de nombre y «Sobre ella» se validan antes de enviar', () => {
  assert.equal(lumaFormProblem('Ágora', 'Prefiero respuestas breves.\nEn castellano.'), null);
  assert.match(lumaFormProblem('x'.repeat(41), '') ?? '', /40/);
  assert.equal(lumaFormProblem('x'.repeat(40), 'y'.repeat(2000)), null);
  assert.match(lumaFormProblem('Luma', 'y'.repeat(2001)) ?? '', /2000/);
  assert.match(lumaFormProblem('Lu\nma', '') ?? '', /control/);
  assert.match(lumaFormProblem('Luma', 'a\u0007b') ?? '', /control/);
});

test('«Consultar con» distingue a Luma de un perfil con el mismo nombre', () => {
  const profiles = [{ id: 'p1', label: 'Atlas' }];
  assert.deepEqual(consultTargetsFor('Ágora', profiles).map(item => item.label), ['Ágora', 'Atlas']);
  const clash = consultTargetsFor('atlas', profiles);
  assert.deepEqual(clash.map(item => [item.id, item.label]), [['library', 'atlas · biblioteca'], ['p1', 'Atlas']]);
});

test('rechaza separadores Unicode y controles C1, y acepta CRLF', () => {
  assert.ok(lumaFormProblem('A B', ''));
  assert.ok(lumaFormProblem('A\u0085B', ''));
  assert.ok(lumaFormProblem('', 'x y'));
  assert.equal(lumaFormProblem('Ana', 'uno\r\ndos'), null);
});

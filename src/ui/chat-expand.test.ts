import assert from 'node:assert/strict';
import test from 'node:test';
import { escapeShrinksChat, expandedFor } from './chat-expand';

test('el panel ampliado se reinicia al cambiar de lugar o cerrarse', () => {
  assert.equal(expandedFor('library', 'library'), 'library');
  assert.equal(expandedFor('library', 'atlas'), null);
  assert.equal(expandedFor('library', null), null);
  assert.equal(expandedFor(null, 'library'), null);
});

test('el primer Escape reduce el chat ampliado y el siguiente cierra el panel', () => {
  assert.equal(escapeShrinksChat('library', 'library'), true);
  assert.equal(escapeShrinksChat(null, 'library'), false);
  assert.equal(escapeShrinksChat('library', null), false);
});

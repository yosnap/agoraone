import assert from 'node:assert/strict';
import test from 'node:test';
import { expandedFor } from './chat-expand';

test('el panel ampliado se reinicia al cambiar de lugar o cerrarse', () => {
  assert.equal(expandedFor('library', 'library'), 'library');
  assert.equal(expandedFor('library', 'atlas'), null);
  assert.equal(expandedFor('library', null), null);
  assert.equal(expandedFor(null, 'library'), null);
});

import assert from 'node:assert/strict';
import test from 'node:test';
import type { Status } from '../api/client';
import { lumaFooter, unverifiedHermesNotice } from './hermes-commit-notice';

const base = { detail: '', csrf: 'x' };

test('el pie habla de Luma y su proveedor', () => {
  assert.equal(lumaFooter(true, null), 'Luma conectada · respuesta real recibida');
  assert.equal(lumaFooter(false, { ...base, state: 'configured' }), 'Luma configurada · respuesta por verificar');
  assert.equal(lumaFooter(false, { ...base, state: 'needs-configuration' }), 'Luma: falta configurar el proveedor');
  assert.equal(lumaFooter(false, null), 'Luma: falta configurar el proveedor');
  assert.equal(lumaFooter(true, null, 'Ágora'), 'Ágora conectada · respuesta real recibida');
});

test('avisa solo cuando el commit instalado no es el verificado', () => {
  const status = (commit: Status['commit']): Status => ({ ...base, state: 'configured', commit });
  assert.equal(unverifiedHermesNotice(null), null);
  assert.equal(unverifiedHermesNotice(status(undefined)), null);
  assert.equal(unverifiedHermesNotice(status({ verified: true, expected: 'd1b46d7', installed: 'd1b46d7', dirty: false })), null);
  assert.equal(unverifiedHermesNotice(status({ verified: null, expected: 'd1b46d7' })), null);
  assert.match(unverifiedHermesNotice(status({ verified: false, expected: 'd1b46d7', installed: 'e9e4349', dirty: false }))!, /esperada d1b46d7, instalada e9e4349\)/);
  assert.match(unverifiedHermesNotice(status({ verified: false, expected: 'd1b46d7', installed: 'd1b46d7', dirty: true }))!, /con cambios locales/);
});

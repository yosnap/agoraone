import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { InvoiceFields } from '../api/core';
import { addVatLine, breakdownWarning, parseAmount, removeVatLine, sumLines, withWorked, worked } from './invoice-breakdown';

const ticket = (extra: Partial<InvoiceFields>): InvoiceFields => ({ supplier: 'Bar', issuedOn: '2026-08-12', total: '22,00', currency: 'EUR', ...extra });

test('los importes se entienden con coma, punto y símbolos', () => {
  assert.deepEqual(['1.234,50', '12,5 €', '7.10', '', 'nada'].map(parseAmount), [1234.5, 12.5, 7.1, null, null]);
});

test('la cuota se calcula de la base y el tipo solo si estaba vacía', () => {
  assert.equal(withWorked(ticket({ base: '20,00', vatRate: '10' })).vat, '2,00');
  assert.equal(withWorked(ticket({ base: '20,00', vatRate: '10', vat: '2,10' })).vat, '2,10');
  assert.equal(withWorked(ticket({ vatRate: '10' })).vat, undefined);
  assert.deepEqual(worked(ticket({ base: '100', withholdingRate: '15' })), { vat: null, withholding: 15 });
});

test('avisa si base más IVA menos IRPF no cuadra con el total por más de dos céntimos', () => {
  assert.equal(breakdownWarning(ticket({ base: '20,00', vatRate: '10' })), null);
  assert.equal(breakdownWarning(ticket({ base: '20,00', vat: '2,02' })), null);
  assert.match(breakdownWarning(ticket({ base: '20,00', vat: '2,50' })) ?? '', /suman 22,50 y el total es 22,00/);
  assert.match(breakdownWarning(ticket({ base: '100,00', vatRate: '21', withholdingRate: '15', total: '121,00' })) ?? '', /suman 106,00/);
  assert.equal(breakdownWarning(ticket({})), null);
});

test('con varios tipos de IVA la base y la cuota son la suma de las líneas y cada cuota se calcula sola', () => {
  const mixed = ticket({ total: '34,10', vatLines: [{ rate: '10', base: '20,00', vat: '' }, { rate: '21', base: '10,00', vat: '2,10' }] });
  assert.equal(sumLines(mixed.vatLines ?? []).base, 30);
  assert.equal(worked(mixed).vat, 4.1);
  assert.equal(breakdownWarning(mixed), null);
  const sent = withWorked(mixed);
  assert.deepEqual([sent.base, sent.vat, sent.vatRate, sent.vatLines?.[0].vat], ['30,00', '4,10', '', '2,00']);
  assert.match(breakdownWarning({ ...mixed, total: '40,00' }) ?? '', /suman 34,10/);
});

test('añadir un tipo parte la línea única en dos y quitar una vuelve a la forma simple', () => {
  const two = addVatLine(ticket({ base: '20,00', vatRate: '10', vat: '2,00' }));
  assert.deepEqual(two.vatLines, [{ rate: '10', base: '20,00', vat: '2,00' }, { rate: '', base: '', vat: '' }]);
  const back = removeVatLine(two, 1);
  assert.deepEqual([back.vatLines, back.base, back.vatRate, back.vat], [[], '20,00', '10', '2,00']);
});

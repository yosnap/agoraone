import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CalendarInfo } from '../api/core';
import { calendarDestination, calendarOption } from './calendar-target';

const base: CalendarInfo = { id: 'personal', title: 'Trabajo', account: 'Personal', kind: 'event', writable: true,
  source: 'google', scopeId: null, confidentiality: 'normal', hidden: false };

test('dos calendarios de Google del mismo nombre enseñan la cuenta de destino', () => {
  const second = { ...base, id: 'empresa', account: 'Empresa' };
  assert.deepEqual([base, second].map(calendarOption), [
    { value: 'personal', label: 'Trabajo · Personal (Google Calendar)' },
    { value: 'empresa', label: 'Trabajo · Empresa (Google Calendar)' },
  ]);
  assert.equal(calendarDestination(second.id, [base, second], false), 'empresa');
});

test('un destino de Google retirado nunca cae en el calendario predeterminado de macOS', () => {
  assert.equal(calendarDestination(base.id, [], true), undefined);
  assert.equal(calendarDestination('', [base], false), undefined);
  assert.equal(calendarDestination('', [], true), null);
});

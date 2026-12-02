import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approveLabel, isNoticeOnly, type WatchedAlert } from '../api/central-alerts';

const base = { key: 'abc', kind: 'web', name: 'Web caída', state: 'pending', reason: null, since: '2026-12-02T08:00:00Z' };
const withErrand = { ...base, errand: { bot: 'Webs', project: 'Acme', repo: 'acme/web', subject: 'Arreglar', body: 'texto' } } as WatchedAlert;
const noticeOnly = { ...base, state: 'notice', reason: 'sin bot elegido', errand: null } as WatchedAlert;

test('con encargo, el botón nombra el bot y no es solo aviso', () => {
  assert.equal(isNoticeOnly(withErrand), false);
  assert.equal(approveLabel(withErrand), 'Aprobar y enviar a Webs');
});

test('sin encargo es solo aviso y no hay botón de enviar', () => {
  assert.equal(isNoticeOnly(noticeOnly), true);
  assert.equal(approveLabel(noticeOnly), '');
});

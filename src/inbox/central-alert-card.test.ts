import assert from 'node:assert/strict';
import { test } from 'node:test';
import { approveLabel, approveNote, canApprove, settledText, isNoticeOnly, type WatchedAlert } from '../api/central-alerts';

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

const launch = { ...base, errand: { mode: 'launch', agent: 'codex', project: 'Acme', repo: 'acme/web', subject: 'Arreglar', body: 'texto' } } as WatchedAlert;

test('un lanzamiento nombra al agente, no a un bot, y avisa del espacio nuevo', () => {
  assert.equal(isNoticeOnly(launch), false);
  assert.equal(approveLabel(launch), 'Arreglar con Codex');
  assert.equal(approveLabel({ ...launch, errand: { ...launch.errand!, agent: 'claude' } }), 'Arreglar con Claude Code');
  assert.match(approveNote(launch), /espacio de trabajo nuevo/);
  assert.match(approveNote(withErrand), /bot Webs/);
});

// The shape the core lists for a launch with a frozen codex agent (no `agent` added by hand to a typed object).
const fromCore = JSON.parse('{"key":"web-down-x","kind":"web","name":"Web Uno","state":"ready","reason":null,"since":"2026-12-02T08:00:00Z","fingerprint":"f","errand":{"mode":"launch","agent":"codex","bot":"Codex","project":"Web Uno","repo":"ejemplo/web","subject":"s","body":"b"}}') as WatchedAlert;

test('la tarjeta usa el agente congelado que lista el núcleo', () => {
  assert.equal(approveLabel(fromCore), 'Arreglar con Codex');
  assert.match(approveNote(fromCore), /Codex/);
});

test('una alerta ya resuelta no ofrece aprobar y muestra su motivo o estado', () => {
  assert.equal(canApprove(fromCore), true);
  for (const state of ['sent', 'failed', 'unsure']) assert.equal(canApprove({ ...fromCore, state }), false);
  assert.equal(settledText({ ...fromCore, state: 'failed', reason: 'Orca no respondió' }), 'Orca no respondió');
  assert.match(settledText({ ...fromCore, state: 'sent' }), /enviÃ³|envió/);
});

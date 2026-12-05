import assert from 'node:assert/strict';
import { test } from 'node:test';
import { assignOptions, canAssign, approveLabel, approveNote, canApprove, cappedNote, settledText, isNoticeOnly, visibilityWarning, type WatchedAlert } from '../api/central-alerts';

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

const issue = { ...base, state: 'ready', screenOnly: true, errand: { mode: 'issue', bot: 'Crear issue', project: 'Acme', repo: 'acme/web', subject: 's', body: 'b' } } as WatchedAlert;
const vscode = { ...issue, errand: { ...issue.errand!, mode: 'vscode', bot: 'VS Code' } } as WatchedAlert;

test('crear issue y abrir en VS Code nombran su botón y no hablan de bots', () => {
  assert.equal(approveLabel(issue), 'Crear la issue');
  assert.match(approveNote(issue), /acme\/web/);
  assert.equal(approveLabel(vscode), 'Abrir en VS Code y copiar el encargo');
  assert.match(approveNote(vscode), /portapapeles/);
  assert.doesNotMatch(approveNote(vscode), /bot/);
});

test('«Asignar a…» ofrece bots, agentes nuevos, issue y VS Code, y no se asigna lo ya enviado', () => {
  const values = assignOptions([{ id: 'b1', name: 'Webs' }]).map(option => option.value);
  assert.deepEqual(values, ['bot:b1', 'agent:claude', 'agent:codex', 'issue', 'vscode']);
  assert.equal(canAssign(issue), true);
  assert.equal(canAssign({ ...issue, state: 'sent' }), false);
});

test('el aviso de la issue distingue público, no comprobado y privado', () => {
  assert.equal(visibilityWarning('public'), 'Este repositorio es público: la issue la verá cualquiera.');
  assert.match(visibilityWarning(null), /No se ha podido comprobar/);
  assert.match(visibilityWarning(undefined), /No se ha podido comprobar/);
  assert.equal(visibilityWarning('private'), '');
  assert.equal(visibilityWarning('internal'), '');
});

test('una alerta cortada por el tope diario lo dice en la tarjeta mientras se pueda actuar', () => {
  assert.equal(cappedNote(withErrand), '');
  assert.match(cappedNote({ ...withErrand, capped: true }), /tope diario.*aprobarla desde aquí/);
  assert.doesNotMatch(cappedNote({ ...noticeOnly, capped: true }), /aprobarla/);
  assert.equal(cappedNote({ ...withErrand, capped: true, state: 'sent' }), '');
});

test('la tarjeta resume la alerta en lenguaje humano y el consejo del aviso no duplica el punto', async () => {
  const { alertSummary, noticeAdvice } = await import('../api/central-alerts');
  assert.equal(alertSummary({ ...withErrand, kind: 'deps' }), 'Dependencias · Acme · acme/web');
  assert.equal(alertSummary({ ...noticeOnly, kind: 'server' }), 'Servidor');
  assert.equal(alertSummary({ ...withErrand, kind: 'deps', name: 'Acme' }), 'Dependencias · acme/web', 'el título no se repite');
  assert.equal(noticeAdvice({ ...noticeOnly, reason: 'Añade el repositorio en Orca.' }), 'Añade el repositorio en Orca.');
  assert.equal(noticeAdvice({ ...noticeOnly, reason: 'Sin bot elegido' }), 'Sin bot elegido.');
});

import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { EventSaveActions } from './event-detail';

const noop = () => undefined;
const render = (hasGuests: boolean, overlapping: boolean, hasDates = true) => renderToStaticMarkup(createElement(EventSaveActions, {
  hasGuests, overlapping, busy: false, hasTitle: true, hasDates, onSaveAnyway: noop, onCancel: noop,
}));

test('el aviso a invitados precede a la confirmación de guardar, también con solapes', () => {
  for (const [overlapping, button] of [[false, 'Guardar los cambios'], [true, 'Guardar de todos modos']] as const) {
    const markup = render(true, overlapping);
    const notice = markup.match(/<p id="([^"]+)"[^>]*>Tiene invitados: tu calendario les avisará del cambio\.<\/p>/);
    assert.ok(notice);
    assert.ok(markup.indexOf(notice[0]) < markup.indexOf(button));
    assert.ok(markup.includes(`aria-describedby="${notice[1]}"`));
    assert.equal(markup.match(/Tiene invitados/g)?.length, 1);
    assert.doesNotMatch(render(false, overlapping), /Tiene invitados|aria-describedby/);
  }
});

test('sin fecha, el botón de envío sigue habilitado para la validación del formulario', () => {
  assert.match(render(true, false, false), /<button type="submit"[^>]*>Guardar los cambios<\/button>/);
  assert.doesNotMatch(render(true, false, false), /<button type="submit"[^>]*disabled/);
  assert.match(render(true, true, false), /<button type="button"[^>]*disabled[^>]*>Guardar de todos modos<\/button>/);
});

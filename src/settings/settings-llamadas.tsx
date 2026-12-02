import { useRef, useState, type FormEvent } from 'react';
import { getCallsLog, getCallsSettings, putCallsSettings, type CallMode, type CallRuleName, type CallsLogPage, type CallsSettings } from '../api/core';
import { ModernSelect } from '../ui/modern-select';
import { Loading, LoadError } from '../ui/load-state';
import { ActionButton } from '../ui/action-button';

const RULE_NAMES: CallRuleName[] = ['meetings', 'commitments', 'orders', 'daily', 'central_alerts'];
const modes = [{ value: 'message', label: 'Mandar un mensaje' }, { value: 'call', label: 'Llamar' }];
const HOUR = /^([01]\d|2[0-3]):[0-5]\d$/;
const STATUS: Record<string, string> = { sent: 'Enviado', busy: 'Llamada en curso', omitted: 'Omitido', failed: 'Falló', no_devices: 'Sin móvil' };
const KIND: Record<string, string> = { message: 'mensaje', call: 'llamada' };
const when = (at: string) => { const d = new Date(at); return Number.isNaN(d.getTime()) ? at : d.toLocaleString('es-ES', { dateStyle: 'short', timeStyle: 'short' }); };

type Form = { cap: string; quietFrom: string; quietTo: string; hour: string };

/** Settings › Llamadas: the rules that notify or call the user's phone by themselves. Everything starts off; switching a
 * rule on counts as confirming those notices. Only text of normal level ever leaves, with a daily cap and quiet hours,
 * and the log below keeps date, rule, kind and state, never the text. */
export function CallsSettingsCard() {
  const [state, setState] = useState<CallsSettings | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const [log, setLog] = useState<CallsLogPage>({ rows: [], page: 1, pages: 1, total: 0 });
  const asked = useRef(false);
  const show = (found: CallsSettings) => { setState(found); setLog({ rows: found.log, page: 1, pages: found.logPages, total: found.logTotal }); setForm({ cap: String(found.cap), quietFrom: found.quietFrom, quietTo: found.quietTo, hour: found.daily.hour ?? '08:30' }); };
  const load = () => {
    setError('');
    getCallsSettings().then(show).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudo leer el ajuste de Llamadas.'));
  };
  if (!asked.current) { asked.current = true; load(); }
  const go = async (page: number) => {
    setBusy(true); setError('');
    try { setLog(await getCallsLog(page)); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo leer el registro.'); }
    finally { setBusy(false); }
  };
  const save = async (changes: Parameters<typeof putCallsSettings>[0], said: string) => {
    setBusy(true); setError(''); setNote('');
    try { show(await putCallsSettings(changes)); setNote(said); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar.'); }
    finally { setBusy(false); }
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;
    const cap = Number(form.cap);
    if (!Number.isInteger(cap) || cap < 1 || cap > 50) { setError('El tope diario va de 1 a 50 avisos.'); return; }
    if (![form.quietFrom, form.quietTo, form.hour].every(value => HOUR.test(value))) { setError('Las horas van como HH:MM.'); return; }
    if (form.quietFrom === form.quietTo) { setError('El silencio no puede empezar y acabar a la misma hora: pon horas distintas.'); return; }
    void save({ cap, quietFrom: form.quietFrom, quietTo: form.quietTo, daily: { hour: form.hour } }, 'Ajuste de Llamadas guardado.');
  };
  if (!state || !form) return <article className="card"><h2>Llamadas</h2>{error ? <LoadError message={error} onRetry={load}/> : <Loading label="Leyendo el ajuste de Llamadas"/>}</article>;
  return <article className="card settings-mail" aria-labelledby="calls-title">
    <div className="card-head"><h2 id="calls-title">Llamadas</h2></div>
    <p>Avisos y llamadas de voz a tu móvil. Todo empieza apagado: encender una regla cuenta como confirmar esos avisos. Solo sale texto de nivel normal, nunca lo «solo en este Mac» ni lo privado, con un tope al día y un horario de silencio. Lo que Watson proponga por su cuenta sale solo cuando pulsas el botón de su tarjeta.</p>
    <h3>Reglas</h3>
    <ul className="install-list">{RULE_NAMES.map(name => <li key={name} className="install-row">
      <label className="check"><input type="checkbox" checked={state[name].on} disabled={busy}
        onChange={event => void save({ [name]: { on: event.target.checked } }, event.target.checked ? 'Regla encendida.' : 'Regla apagada: no se avisará por ella.')}/> {state.labels[name] ?? name}</label>
      <ModernSelect value={state[name].mode} options={modes} disabled={busy} onChange={mode => void save({ [name]: { mode: mode as CallMode } }, 'Regla guardada.')}/>
    </li>)}</ul>
    <small className="muted">«Alertas críticas de Central» avisa al móvil de cada alerta crítica con un código de seis cifras: respondiendo «SÍ código» se manda el arreglo al bot de Orca y con «NO código» se descarta. Una llamada solo avisa; el código llega después en un mensaje. Saltar el silencio con alertas críticas se elige en la tarjeta de Alertas de Central.</small>
    <form className="field-row" onSubmit={submit}>
      <label className="field">Hora del resumen del día<input value={form.hour} inputMode="numeric" onChange={event => setForm({ ...form, hour: event.target.value })} placeholder="08:30"/></label>
      <label className="field">Tope al día<input inputMode="numeric" value={form.cap} onChange={event => setForm({ ...form, cap: event.target.value })}/></label>
      <label className="field">Silencio desde<input value={form.quietFrom} inputMode="numeric" onChange={event => setForm({ ...form, quietFrom: event.target.value })} placeholder="22:00"/></label>
      <label className="field">Silencio hasta<input value={form.quietTo} inputMode="numeric" onChange={event => setForm({ ...form, quietTo: event.target.value })} placeholder="08:00"/></label>
      <ActionButton icon="save" label="Guardar" tone="primary" type="submit" disabled={busy}/>
    </form>
    <small className="muted">Durante el horario de silencio no se avisa ni se llama. Al llegar al tope del día, no se manda nada más hasta mañana.</small>
    <h3>Registro reciente</h3>
    {log.rows.length === 0 ? <small className="muted">Todavía no se ha enviado ni omitido nada. El registro guarda la fecha, la regla, el tipo y el estado; nunca el texto.</small>
      : <ul className="install-list">{log.rows.map((row, index) => <li key={`${row.at}-${index}`} className="install-row">
        <span>{when(row.at)} · {state.labels[row.rule as CallRuleName] ?? row.rule} · {KIND[row.kind] ?? row.kind}</span>
        <small>{STATUS[row.status] ?? row.status}{row.motive ? ` (${row.motive})` : ''}</small></li>)}</ul>}
    {log.pages > 1 && <div className="field-row" aria-label="Paginación del registro">
      <ActionButton icon="back" label="← Anterior" disabled={busy || log.page <= 1} onClick={() => void go(log.page - 1)}/>
      <small className="muted" role="status">Página {log.page} de {log.pages}</small>
      <ActionButton icon="play" tone="neutral" label="Siguiente →" disabled={busy || log.page >= log.pages} onClick={() => void go(log.page + 1)}/>
    </div>}
    {note && <span className="ok-note" role="status">{note}</span>}{error && <LoadError message={error}/>}
  </article>;
}

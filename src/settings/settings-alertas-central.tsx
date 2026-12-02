import { useRef, useState } from 'react';
import { getAlertsWatchSettings, saveAlertsWatchSettings, LAUNCH_AGENTS, type AlertBotKind, type LaunchAgent, type AlertsWatchSettings, type AlertsWatchSettingsIn } from '../api/central-alerts';
import { ModernSelect } from '../ui/modern-select';
import { RepoFolders } from './repo-folders';
import { Loading, LoadError } from '../ui/load-state';

const KINDS: { kind: AlertBotKind; label: string }[] = [{ kind: 'web', label: 'Webs' }, { kind: 'ssl', label: 'Certificados SSL' }, { kind: 'deps', label: 'Dependencias' }];
const MINUTE_CHOICES = [2, 5, 10, 15, 30];
/** The saved interval is always an option, even when it is not one of the usual ones. */
export const minutesOptions = (saved: number) => (MINUTE_CHOICES.includes(saved) ? MINUTE_CHOICES : [...MINUTE_CHOICES, saved].sort((a, b) => a - b))
  .map(value => ({ value: String(value), label: `Cada ${value} min` }));
export const launchOptions = Object.entries(LAUNCH_AGENTS).map(([value, label]) => ({ value, label }));
const botOptions = (state: AlertsWatchSettings) => [{ value: '', label: 'Sin bot (solo aviso)' }, ...state.available.map(bot => ({ value: bot.id, label: bot.name }))];

/** Settings › Alertas de Central: everything starts off. The rule only watches and prepares the errand; sending is always an approval. */
export function CentralAlertsSettingsCard() {
  const [state, setState] = useState<AlertsWatchSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const asked = useRef(false);
  const load = () => { setError(''); getAlertsWatchSettings().then(setState).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudo leer el ajuste.')); };
  if (!asked.current) { asked.current = true; load(); }
  const save = async (changes: AlertsWatchSettingsIn) => {
    setBusy(true); setError('');
    try { setState(await saveAlertsWatchSettings(changes)); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar.'); }
    finally { setBusy(false); }
  };
  if (!state) return <article className="card"><h2>Alertas críticas de Central</h2>{error ? <LoadError message={error} onRetry={load}/> : <Loading label="Leyendo el ajuste"/>}</article>;
  const options = botOptions(state);
  return <article className="card" aria-labelledby="central-alerts-title">
    <div className="card-head"><h2 id="central-alerts-title">Alertas críticas de Central</h2></div>
    <p>AgoraOne vigila las alertas críticas de Central y prepara un encargo de arreglo para un bot de Orca. Nada se envía solo: aparece en la Bandeja y se manda al pulsar «Aprobar y enviar». Todo empieza apagado.</p>
    {state.problem && <LoadError message={`Orca: ${state.problem}`}/>}
    {error && <LoadError message={error}/>}
    <label className="check"><input type="checkbox" checked={state.enabled} disabled={busy} onChange={event => void save({ enabled: event.target.checked })}/> Vigilar las alertas críticas</label>
    <div className="field-row">
      <label className="field">Intervalo<ModernSelect value={String(state.minutes)} options={minutesOptions(state.minutes)} disabled={busy} onChange={value => void save({ minutes: Number(value) })}/></label>
    </div>
    <h3>Bot por tipo de alerta</h3>
    <div className="field-row">{KINDS.map(({ kind, label }) => <label key={kind} className="field">{label}
      <ModernSelect value={state.bots[kind] ?? ''} options={options} disabled={busy} onChange={value => void save({ bots: { [kind]: value || null } })}/></label>)}
      <label className="field">Servidores<ModernSelect value={state.serverBot ?? ''} options={options} disabled={busy} onChange={value => void save({ serverBot: value || null })}/></label>
    </div>
    <div className="field-row">
      <label className="field">Sin bot, arreglar con<ModernSelect value={state.launchAgent} options={launchOptions} disabled={busy} onChange={value => void save({ launchAgent: value as LaunchAgent })}/></label>
    </div>
    <p className="muted">Si una alerta de un proyecto no tiene bot pero su repositorio está en Orca, la Bandeja ofrece abrir un espacio nuevo con este agente. Solo al pulsar el botón, viendo el encargo exacto.</p>
    <label className="check"><input type="checkbox" checked={state.telegram} disabled={busy} onChange={event => void save({ telegram: event.target.checked })}/> Avisar también por Telegram (con botones Aprobar y Descartar; requiere el módulo Telegram y un chat emparejado)</label>
    <label className="check"><input type="checkbox" checked={state.notifyResolved} disabled={busy} onChange={event => void save({ notifyResolved: event.target.checked })}/> Avisar cuando una alerta ya se haya resuelto en Central (un mensaje corto por el mismo canal, nunca una llamada)</label>
    <label className="check"><input type="checkbox" checked={state.skipQuiet} disabled={busy} onChange={event => void save({ skipQuiet: event.target.checked })}/> Saltar el horario de silencio con alertas críticas</label>
    <RepoFolders/>
  </article>;
}

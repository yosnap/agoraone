import { useRef, useState } from 'react';
import { getAlertsWatchSettings, saveAlertsWatchSettings, type AlertBotKind, type AlertsWatchSettings, type AlertsWatchSettingsIn } from '../api/central-alerts';
import { ModernSelect } from '../ui/modern-select';
import { Loading, LoadError } from '../ui/load-state';

const KINDS: { kind: AlertBotKind; label: string }[] = [{ kind: 'web', label: 'Webs' }, { kind: 'ssl', label: 'Certificados SSL' }, { kind: 'deps', label: 'Dependencias' }];
const MINUTES = [2, 5, 10, 15, 30].map(value => ({ value: String(value), label: `Cada ${value} min` }));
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
      <label className="field">Intervalo<ModernSelect value={String(state.minutes)} options={MINUTES} disabled={busy} onChange={value => void save({ minutes: Number(value) })}/></label>
    </div>
    <h3>Bot por tipo de alerta</h3>
    <div className="field-row">{KINDS.map(({ kind, label }) => <label key={kind} className="field">{label}
      <ModernSelect value={state.bots[kind] ?? ''} options={options} disabled={busy} onChange={value => void save({ bots: { [kind]: value || null } })}/></label>)}
      <label className="field">Servidores<ModernSelect value={state.serverBot ?? ''} options={options} disabled={busy} onChange={value => void save({ serverBot: value || null })}/></label>
    </div>
    <label className="check"><input type="checkbox" checked={state.skipQuiet} disabled={busy} onChange={event => void save({ skipQuiet: event.target.checked })}/> Saltar el horario de silencio con alertas críticas</label>
  </article>;
}

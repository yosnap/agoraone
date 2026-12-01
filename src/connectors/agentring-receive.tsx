import { useCallback, useEffect, useState } from 'react';
import { getAgentringReceive, setAgentringReceive, type ReceiveState, type ReceiveStatus } from '../api/core';
import { ActionButton } from '../ui/action-button';

const message = (error: unknown) => error instanceof Error ? error.message : 'No se pudo hacer.';

export const receiveStateLabel: Record<ReceiveState, string> = { stopped: 'Apagado', starting: 'Arrancando…', connected: 'Conectado', error: 'Con error' };

/** True when the switch can be pressed: turning it off is always allowed; turning it on needs the connector, the Gemini key and the module. */
export const receiveSwitchEnabled = (status: ReceiveStatus | null, busy: boolean) =>
  !busy && status !== null && (status.enabled || (status.canEnable && status.module_on !== false));

/** Presentational part: the «Recibir llamadas» switch with its state, the warnings and the latest incoming calls (time, duration, ending). */
export function ReceiveCallsView({ status, busy, problem, onToggle }: {
  status: ReceiveStatus | null; busy: boolean; problem: string; onToggle: (enabled: boolean) => void;
}) {
  const on = status?.enabled === true;
  const why = status && !status.enabled && !status.canEnable ? status.message : status?.module_on === false && !status.enabled ? 'El módulo Llamadas está apagado: enciéndelo en Ajustes.' : null;
  return <>
    <h4>Recibir llamadas</h4>
    <p className="muted">Con el interruptor encendido AgoraOne mantiene <code>agentring serve --ai</code> para que tu agente salga conectado en el móvil y puedas llamarlo.
      Por teléfono solo consulta, en lectura, las notas normales del cerebro; y si le pides que te devuelva la llamada, solo deja una propuesta en la Bandeja que tú confirmas.
      De cada llamada solo se guardan la hora, la duración y cómo terminó, nunca lo hablado.</p>
    <label className="field-row">
      <input type="checkbox" role="switch" checked={on} aria-checked={on} disabled={!receiveSwitchEnabled(status, busy)}
        onChange={event => onToggle(event.target.checked)}/>
      <span>Recibir llamadas</span>
    </label>
    {status && <p>Estado: <span className={`status-badge ${status.state === 'connected' ? 'good' : 'paused'}`}>{receiveStateLabel[status.state]}</span></p>}
    {why && <p className="muted">{why}</p>}
    {status?.enabled && status.message && <p className="muted">{status.message}</p>}
    {status?.otherServe && <p role="alert" className="error">Otro <code>agentring serve</code> usa la misma clave del relé: ciérralo para que este agente se conecte.</p>}
    {status && status.calls.length > 0 && <>
      <p className="muted">Últimas llamadas recibidas</p>
      <ul>{status.calls.map(call => <li key={call.callId}>{call.endedAt} · {call.durationSeconds} s · {call.endReason}</li>)}</ul></>}
    {problem && <p role="alert" className="error">{problem}</p>}
  </>;
}

export function ReceiveCalls() {
  const [status, setStatus] = useState<ReceiveStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const refresh = useCallback(() => getAgentringReceive().then(setStatus, error => setProblem(message(error))), []);
  useEffect(() => { void refresh(); const timer = setInterval(() => void refresh(), 4000); return () => clearInterval(timer); }, [refresh]);
  const toggle = async (enabled: boolean) => {
    setBusy(true); setProblem('');
    try { setStatus(await setAgentringReceive(enabled)); } catch (error) { setProblem(message(error)); } finally { setBusy(false); }
  };
  return <ReceiveCallsView status={status} busy={busy} problem={problem} onToggle={enabled => void toggle(enabled)}/>;
}

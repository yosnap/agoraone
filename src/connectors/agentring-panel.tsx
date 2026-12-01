import { useState } from 'react';
import { confirmHermesConnect, getAgentringStatus, previewHermesConnect, type AgentringStatus, type HermesPreview } from '../api/core';
import { ActionButton } from '../ui/action-button';
import { GeminiKey } from './agentring-gemini';
import { ReceiveCalls } from './agentring-receive';
import type { ExtraProps } from './connector-extras';

type Probe = { agentName: string | null; agentOnline: boolean; deviceCount: number; version: string | null };

const isProbe = (value: unknown): value is Probe =>
  typeof value === 'object' && value !== null && typeof (value as Probe).agentOnline === 'boolean' && typeof (value as Probe).deviceCount === 'number';

const message = (error: unknown) => error instanceof Error ? error.message : 'No se pudo hacer.';

/** Llamadas (agentring): what the relay says after «Probar», the state of the child process and «Conectar con Hermes»,
 * which shows what would change in ~/.hermes, asks for confirmation and only then writes (with a backup first). */
export function AgentringPanel({ tested }: ExtraProps) {
  const [status, setStatus] = useState<AgentringStatus | null>(null);
  const [preview, setPreview] = useState<HermesPreview | null>(null);
  const [result, setResult] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const run = async (work: () => Promise<void>) => {
    setBusy(true); setProblem('');
    try { await work(); } catch (error) { setProblem(message(error)); } finally { setBusy(false); }
  };
  const check = () => run(async () => setStatus(await getAgentringStatus()));
  const review = () => run(async () => { setResult(''); setPreview(await previewHermesConnect()); });
  const apply = () => run(async () => {
    if (!preview) return;
    const done = await confirmHermesConnect(preview.digest);
    setPreview(null);
    setResult(done.backup ? `Hecho. La copia previa está en profile-backups/${done.backup}.` : 'Hecho. No había nada que copiar antes.');
  });

  return <>
    <p>Avisos y llamadas de voz a tu móvil mediante un relé de agentring (propio o <strong>agentring.io</strong>). La clave <strong>ak_…</strong> se
      guarda solo en el Llavero. AgoraOne arranca <code>agentring mcp</code> mientras el módulo está encendido y lo para al apagarlo o al cerrar.</p>
    {isProbe(tested) && <p><strong>Relé {tested.version ?? 'sin versión'}</strong>: agente {tested.agentName ?? 'sin nombre'} {tested.agentOnline ? 'conectado' : 'sin conectar'}
      · {tested.deviceCount} {tested.deviceCount === 1 ? 'móvil' : 'móviles'}.</p>}
    <div className="actions"><ActionButton icon="refresh" label="Ver estado del proceso" busyLabel={busy && 'Comprobando…'} disabled={busy} onClick={check}/></div>
    {status && <div>
      <p><span className={`status-badge ${status.running ? 'good' : 'paused'}`}>{status.running ? 'En marcha' : 'Parado'}</span> {status.installed ? 'agentring está instalado.' : 'agentring no está instalado.'}</p>
      {status.message && <p className="muted">{status.message}</p>}
      {!status.installed && <p><code>{status.install}</code></p>}
    </div>}
    <GeminiKey/>
    <ReceiveCalls/>
    <h4>Conectar con Hermes</h4>
    <p className="muted">Ejecuta <code>agentring connect hermes</code> sin consulta. Antes ves qué cambia; solo si confirmas, AgoraOne guarda una copia de lo que existe
      en <code>profile-backups</code> y después hace el cambio. Nunca toca <code>~/.hermes/hermes-agent</code>.</p>
    <div className="actions"><ActionButton icon="eye" label="Ver qué cambiaría" busyLabel={busy && 'Revisando…'} disabled={busy || status?.module_on === false} onClick={review}/></div>
    {status?.module_on === false && <p className="muted">El módulo Llamadas está apagado: enciéndelo en Ajustes para poder conectar con Hermes.</p>}
    {preview && <div>
      <p>Carpeta de Hermes: <code>{preview.hermesHome}</code>. Se guardará copia de: {preview.willBackUp.length ? preview.willBackUp.join(', ') : 'nada (no existe aún)'}.</p>
      <pre>{JSON.stringify(preview.changes, null, 2)}</pre>
      <div className="actions"><ActionButton icon="check" tone="primary" label="Confirmar y conectar" busyLabel={busy && 'Conectando…'} disabled={busy} onClick={apply}/>
        <ActionButton icon="close" label="Cancelar" disabled={busy} onClick={() => setPreview(null)}/></div>
    </div>}
    {result && <p role="status">{result}</p>}
    {problem && <p role="alert" className="error">{problem}</p>}
  </>;
}

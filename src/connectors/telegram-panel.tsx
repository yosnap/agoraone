import { useState } from 'react';
import { forgetTelegramPairing, getTelegramPairing, newTelegramCode, type TelegramCode, type TelegramPairing } from '../api/central-alerts';
import { deleteConnector, putConnector, testConnector, type Connector } from '../api/core';
import { ActionButton } from '../ui/action-button';
import type { ExtraProps } from './connector-extras';

const message = (error: unknown) => error instanceof Error ? error.message : 'No se pudo hacer.';

type Configured = { hasKey?: boolean; paired?: boolean; pairedAt?: string | null; codePending?: boolean };
const pairingOf = (connector: Connector): TelegramPairing => {
  const saved = connector.state.configured as Configured;
  return { paired: !!saved.paired, pairedAt: saved.pairedAt ?? null, codePending: !!saved.codePending };
};
const hourOf = (iso: string) => new Date(iso).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });

/** Telegram: the token of the user's own bot (only in the Llavero), and the pairing with one chat by a one-use code. */
export function TelegramPanel({ connector }: ExtraProps) {
  const [hasKey, setHasKey] = useState(!!(connector.state.configured as Configured).hasKey);
  const [pairing, setPairing] = useState<TelegramPairing>(() => pairingOf(connector));
  const [token, setToken] = useState('');
  const [code, setCode] = useState<TelegramCode | null>(null);
  const [note, setNote] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const run = async (work: () => Promise<string | void>) => {
    setBusy(true); setProblem(''); setNote('');
    try { setNote((await work()) ?? ''); } catch (error) { setProblem(message(error)); } finally { setBusy(false); }
  };
  const apply = (next: Connector) => {
    const saved = next.state.configured as Configured;
    setHasKey(!!saved.hasKey); setPairing(pairingOf(next));
    if (!saved.codePending) setCode(null);
  };
  const save = () => run(async () => { apply(await putConnector(connector.id, { key: token.trim() })); setToken(''); return 'Token guardado en el Llavero.'; });
  const test = () => run(async () => {
    const found = await testConnector<{ bot?: string }>(connector.id, token.trim() ? { key: token.trim() } : {});
    return found.bot ? `El bot @${found.bot} responde.` : 'El bot responde.';
  });
  const forget = () => run(async () => { apply(await deleteConnector(connector.id)); setCode(null); return 'Token y emparejado olvidados.'; });
  const refresh = () => run(async () => { setPairing(await getTelegramPairing()); });
  const generate = () => run(async () => { setCode(await newTelegramCode()); setPairing(await getTelegramPairing()); });
  const unpair = () => run(async () => { setPairing(await forgetTelegramPairing()); setCode(null); return 'Chat olvidado.'; });

  return <>
    <p>Avisos de las alertas críticas de Central en un bot de Telegram tuyo, con los botones <strong>Aprobar</strong> y <strong>Descartar</strong>.
      Crea el bot con @BotFather y pega aquí su token: se guarda solo en el Llavero y nunca vuelve a esta pantalla. El aviso corto pasa por los
      servidores de Telegram y nunca lleva el detalle de la alerta.</p>
    <p>Token: <span className={`status-badge ${hasKey ? 'good' : 'paused'}`}>{hasKey ? 'Guardado' : 'Falta'}</span></p>
    <div className="field-row">
      <label className="field">{hasKey ? 'Cambiar el token del bot' : 'Token del bot'}
        <input type="password" autoComplete="off" spellCheck={false} value={token} placeholder={hasKey ? 'Hay un token guardado' : '123456:ABC…'}
          onChange={event => setToken(event.target.value)}/></label>
      <span className="actions">
        <ActionButton icon="play" label="Probar" disabled={busy || (!hasKey && !token.trim())} onClick={test}/>
        <ActionButton icon="save" tone="primary" label="Guardar" disabled={busy || !token.trim()} onClick={save}/>
        {hasKey && <ActionButton icon="close" label="Olvidar" disabled={busy} onClick={forget}/>}
      </span>
    </div>
    <h4>Emparejar el chat</h4>
    <p>Estado: <span className={`status-badge ${pairing.paired ? 'good' : 'paused'}`}>{pairing.paired ? 'Emparejado' : 'Sin emparejar'}</span>
      {pairing.paired && pairing.pairedAt ? ` desde ${new Date(pairing.pairedAt).toLocaleDateString('es-ES')}` : ''}</p>
    <p className="muted">Genera un código, envíaselo a tu bot por Telegram y vuelve a mirar el estado. El código es de un solo uso y caduca en unos 10
      minutos; solo atiende el chat y el usuario que lo envíen, y todo lo demás se ignora.</p>
    {code && <p>Tu código: <code>{code.code}</code> (caduca a las {hourOf(code.expiresAt)}). No se vuelve a mostrar.</p>}
    <div className="actions">
      <ActionButton icon="plus" tone="primary" label="Generar código" disabled={busy || !hasKey} onClick={generate}/>
      <ActionButton icon="refresh" label="Comprobar el emparejado" disabled={busy} onClick={refresh}/>
      {pairing.paired && <ActionButton icon="close" label="Olvidar el chat" disabled={busy} onClick={unpair}/>}
    </div>
    {note && <span className="ok-note" role="status">{note}</span>}
    {problem && <p role="alert" className="error">{problem}</p>}
  </>;
}

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  connectGoogleCalendar, forgetGoogleCalendar, getGoogleCalendarAccounts, getGoogleCalendarFlow,
  type GoogleCalendarAccount, type GoogleCalendarFlow,
} from '../api/calendar-google';
import { ActionButton } from '../ui/action-button';
import { LoadError } from '../ui/load-state';
import { keystoreLabel } from '../ui/platform';

export function GoogleCalendarAccountRow({ account, confirming, busy, onReconnect, onAsk, onConfirm, onCancel }: {
  account: GoogleCalendarAccount; confirming: boolean; busy: boolean;
  onReconnect: () => void; onAsk: () => void; onConfirm: () => void; onCancel: () => void;
}) {
  return <li className="install-row">
    <span>{account.label}<small className="muted"> · {account.state === 'connected' ? 'Conectada'
      : account.state === 'reconnect' ? 'Vuelve a conectar' : 'Almacén de credenciales no disponible'}</small></span>
    {confirming ? <span className="field-row" role="group" aria-label={`Confirmar olvidar ${account.label}`}>
      <small>¿Olvidar «{account.label}»? Sus eventos se conservan en Google Calendar.</small>
      <span className="actions">
        <ActionButton icon="trash" label="Olvidar cuenta" tone="danger" disabled={busy} onClick={onConfirm}/>
        <ActionButton icon="close" label="Cancelar" disabled={busy} onClick={onCancel}/>
      </span>
    </span> : <span className="actions">
      <button type="button" className="button" disabled={busy} onClick={onReconnect}>Volver a conectar</button>
      <ActionButton icon="trash" label="Olvidar" tone="danger" disabled={busy} onClick={onAsk}/>
    </span>}
  </li>;
}

export function GoogleCalendarSettings({ onChanged }: { onChanged: () => void }) {
  const [accounts, setAccounts] = useState<GoogleCalendarAccount[]>([]);
  const [form, setForm] = useState<{ accountId?: string; label: string; clientId: string } | null>(null);
  const [flow, setFlow] = useState<GoogleCalendarFlow | null>(null);
  const [forget, setForget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const secret = useRef<HTMLInputElement>(null);
  const load = useCallback(async () => {
    try { setAccounts((await getGoogleCalendarAccounts()).accounts); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudieron leer las cuentas de Google.'); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const waiting = flow?.state === 'waiting' ? flow.id : null;
  useEffect(() => {
    if (!waiting) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const found = await getGoogleCalendarFlow(waiting);
        if (!active) return;
        setFlow(found);
        if (found.state === 'waiting') timer = setTimeout(poll, 1200);
        else if (found.state === 'connected') {
          setForm(null);
          void load();
          onChanged();
        }
      } catch (failure) {
        if (!active) return;
        setFlow(null);
        setError(failure instanceof Error ? failure.message : 'No se pudo consultar la conexión con Google.');
      }
    };
    timer = setTimeout(poll, 600);
    return () => { active = false; clearTimeout(timer); };
  }, [waiting, load, onChanged]);

  const connect = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!form || busy || waiting) return;
    const clientSecret = secret.current?.value.trim() || null;
    if (secret.current) secret.current.value = '';
    setBusy(true); setError(''); setFlow(null);
    try {
      const found = await connectGoogleCalendar({ ...form, clientSecret });
      setFlow(found);
      if (found.state === 'connected') { setForm(null); void load(); onChanged(); }
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo abrir la conexión con Google.'); }
    finally { setBusy(false); }
  };
  const disconnect = async (id: string) => {
    setBusy(true); setError('');
    try {
      await forgetGoogleCalendar(id);
      setForget(null);
      if (form?.accountId === id) setForm(null);
      void load(); onChanged();
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo olvidar esa cuenta.'); }
    finally { setBusy(false); }
  };

  return <section aria-labelledby="google-calendars-title">
    <h3 id="google-calendars-title">Google Calendar</h3>
    <p>Conecta las cuentas que quieras consultar en la Agenda. El permiso se guarda en {keystoreLabel}.</p>
    {accounts.length > 0 && <ul className="install-list">{accounts.map(account => <GoogleCalendarAccountRow key={account.id}
      account={account} confirming={forget === account.id} busy={busy || Boolean(waiting)} onReconnect={() => {
        setError(''); setFlow(null); setForm({ accountId: account.id, label: account.label, clientId: account.clientId });
      }} onAsk={() => setForget(account.id)} onConfirm={() => void disconnect(account.id)} onCancel={() => setForget(null)}/>)}</ul>}
    {!form && <button type="button" className="button" disabled={busy || Boolean(waiting)} onClick={() => {
      setError(''); setFlow(null); setForm({ label: '', clientId: '' });
    }}>Añadir cuenta de Google</button>}
    {form && <form onSubmit={event => void connect(event)}>
      <p className="muted">En Google Cloud, habilita Google Calendar API. En Google Auth Platform › Clientes, crea un cliente de tipo
        «App de escritorio». AgoraOne prepara la redirección automáticamente. Si el público es Externo, puedes usar el mismo ID y
        secreto con cada cuenta autorizada.</p>
      <fieldset disabled={busy || Boolean(waiting)}>
        <label className="field">Nombre de la cuenta<input value={form.label} required maxLength={100}
          onChange={event => setForm({ ...form, label: event.target.value })}/></label>
        <label className="field">ID de cliente OAuth<input value={form.clientId} required maxLength={250} spellCheck={false}
          onChange={event => setForm({ ...form, clientId: event.target.value })}/></label>
        <label className="field">Secreto del cliente (si Google lo da)<input ref={secret} key={form.accountId ?? 'nueva'}
          type="password" autoComplete="new-password" maxLength={1024}/></label>
        <div className="field-row">
          <button type="submit" className="button primary">Conectar con Google</button>
          <button type="button" className="button" onClick={() => { setForm(null); setFlow(null); }}>Cancelar</button>
        </div>
      </fieldset>
    </form>}
    {waiting && <p role="status">Continúa en el navegador para autorizar el calendario.</p>}
    {flow?.state === 'connected' && <p className="ok-note" role="status">Cuenta conectada.</p>}
    {(error || flow?.message) && <LoadError message={error || flow?.message || ''}/>}
  </section>;
}

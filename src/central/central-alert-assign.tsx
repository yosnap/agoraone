import { useState } from 'react';
import { approveAlert, approvedNote, dismissAlert, type WatchedAlert } from '../api/central-alerts';
import { CentralAlertCard } from '../inbox/central-alert-card';
import { AssignAlert } from '../inbox/assign-alert';

/** «Asignar a…» in the alerts of Central, for criticals and notices: pick the destination, read the exact errand, confirm. */
export function CentralAlertAssign({ alertKey }: { alertKey: string }) {
  const [open, setOpen] = useState(false);
  const [frozen, setFrozen] = useState<WatchedAlert | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const act = async (work: () => Promise<unknown>, done: string, close: boolean) => {
    setBusy(true); setError('');
    try { await work(); setSaid(done); if (close) { setFrozen(null); setOpen(false); } }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo completar la acción.'); }
    finally { setBusy(false); }
  };
  if (!open) return <div className="actions">{said && <span className="muted" role="status">{said}</span>}<button type="button" className="button" onClick={() => { setOpen(true); setSaid(''); }}>Asignar a…</button></div>;
  return <div className="central-assign">
    <AssignAlert alertKey={alertKey} busy={busy} onFrozen={item => { setFrozen(item); setError(''); }} onError={setError}/>
    {error && <p className="error-note" role="alert">{error}</p>}
    {frozen && <ul className="inbox-cards"><CentralAlertCard alert={frozen} busy={busy}
      onApprove={() => void act(() => approveAlert(frozen.key, frozen.fingerprint ?? ''), approvedNote(frozen), true)}
      onDismiss={() => void act(() => dismissAlert(frozen.key), 'Asignación descartada.', true)}/></ul>}
    <button type="button" className="button" disabled={busy} onClick={() => { setOpen(false); setFrozen(null); }}>Cerrar</button>
  </div>;
}

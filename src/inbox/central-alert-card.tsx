import { useState } from 'react';
import { approveAlert, dismissAlert, getWatchedAlerts, isNoticeOnly, canApprove, settledText, canAssign, alertSummary, noticeAdvice, approveLabel, approveNote, approvedNote, cappedNote, type WatchedAlert } from '../api/central-alerts';
import { LoadError } from '../ui/load-state';
import { AssignAlert } from './assign-alert';
import { IssueVisibilityNotice } from './issue-visibility-notice';
import { useMountEffect } from '../ui/use-mount-effect';

/** A critical alert from Central: the exact errand that would go to the Orca bot (text as data) and the two buttons. */
export function CentralAlertCard({ alert, busy, onApprove, onDismiss, onFrozen, onError }: { alert: WatchedAlert; busy: boolean; onApprove: () => void; onDismiss: () => void;
  onFrozen?: (alert: WatchedAlert) => void; onError?: (message: string) => void }) {
  const notice = isNoticeOnly(alert);
  return <li className="card inbox-card central-alert-card">
    <div className="card-head"><h3>{alert.name}</h3><span className="muted">{notice ? 'Solo aviso' : alert.screenOnly ? 'Aviso de Central' : 'Alerta crítica'}</span></div>
    {cappedNote(alert) && <p className="fiscal-warning" role="note">{cappedNote(alert)}</p>}
    <p className="muted">{alertSummary(alert)}</p>
    {alert.detail && <p className="alert-detail"><strong>Central dice:</strong> {alert.detail}</p>}
    {notice ? <><p className="muted">Solo es un aviso: desde aquí no se puede enviar nada por ella.</p>
        <p className="alert-advice"><strong>Qué hacer:</strong> {noticeAdvice(alert)}</p></>
      : <>
        <details className="errand-details"><summary>Ver el encargo</summary>
          <p><strong>{alert.errand!.subject}</strong></p>
          <pre className="errand-text">{alert.errand!.body}</pre>
        </details>
        <p className="muted">{approveNote(alert)}</p>
        {alert.errand!.mode === 'issue' && canApprove(alert) && <IssueVisibilityNotice alertKey={alert.key}/>}
      </>}
    <div className="inbox-actions">
      {onFrozen && onError && canAssign(alert) && <AssignAlert alertKey={alert.key} busy={busy} onFrozen={onFrozen} onError={onError}/>}
      {!notice && !canApprove(alert) && <span className="muted">{settledText(alert)}</span>}
      {!notice && canApprove(alert) && <button type="button" className="button primary" disabled={busy} onClick={onApprove}>{approveLabel(alert)}</button>}
      <button type="button" className="button" disabled={busy} onClick={onDismiss}>Descartar</button>
    </div>
  </li>;
}

/** The pending critical alerts of Central, above the rest of the Bandeja. Nothing is sent without the button. */
export function CentralAlerts({ onNote }: { onNote: (text: string) => void }) {
  const [alerts, setAlerts] = useState<WatchedAlert[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = () => { getWatchedAlerts().then(data => setAlerts(data.alerts)).catch(() => setAlerts([])); };
  useMountEffect(() => { load(); });
  const act = async (work: () => Promise<unknown>, said: string) => {
    setBusy(true); setError('');
    try { await work(); onNote(said); load(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo completar la acción.'); load(); }  // the errand may have changed: show the current one
    finally { setBusy(false); }
  };
  if (alerts.length === 0 && !error) return null;  // a notice appears here once the user assigns it from the alerts of Central
  return <div className="inbox-group">
    <h2>Alertas críticas de Central <span className="muted">· {alerts.length}</span></h2>
    {error && <LoadError message={error}/>}
    <ul className="inbox-cards central-alerts-list">{alerts.map(alert => <CentralAlertCard key={alert.key} alert={alert} busy={busy}
      onApprove={() => void act(() => approveAlert(alert.key, alert.fingerprint ?? ''), approvedNote(alert))}
      onFrozen={frozen => setAlerts(list => list.some(a => a.key === frozen.key) ? list.map(a => a.key === frozen.key ? frozen : a) : [frozen, ...list])} onError={setError}
      onDismiss={() => void act(() => dismissAlert(alert.key), 'Alerta descartada.')}/>)}</ul>
  </div>;
}

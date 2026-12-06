import { isNoticeOnly, canApprove, settledText, canAssign, alertSummary, noticeAdvice, approveLabel, approveNote, cappedNote, type WatchedAlert } from '../api/central-alerts';
import { AssignAlert } from './assign-alert';
import { IssueVisibilityNotice } from './issue-visibility-notice';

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

import { useState } from 'react';
import { SourceIcon } from './inbox-tools';
import { reviewCall, type CallSummary, type InboxState } from '../api/core';
import { when } from './inbox-labels';

const kinds: Record<CallSummary['kind'], string> = { missed: 'Perdida', declined: 'Rechazada', ended: 'Terminada', message: 'Mensaje' };
const turns: Record<NonNullable<CallSummary['turnState']>, string> = {
  pending: 'Watson la leerá en cuanto pueda', manual: 'Sin revisar (o la lectura no salió: puedes reintentarla)', running: 'Watson la está leyendo', done: 'Revisada por Watson'
};

/** One call's card in the Bandeja. Its text (the reason of a missed call or what was said) is shown as plain data and
 * never triggers anything: Watson reads an answered call once, in a new conversation, and only proposes (the user
 * confirms each proposal on screen). In discreet mode the text is not shown. */
export function CallCard({ item, discreet, onDecide, onOpenAssistant, onNote }: {
  item: CallSummary; discreet: boolean; onDecide: (state: InboxState) => void; onOpenAssistant: () => void; onNote: (note: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const pending = item.state === 'pending';
  const review = async () => {
    setBusy(true); setProblem('');
    try { await reviewCall(item.id); onNote('Watson lee la llamada en una conversación nueva del Asistente.'); }
    catch (failure) { setProblem(failure instanceof Error ? failure.message : 'No se pudo revisar la llamada.'); }
    finally { setBusy(false); }
  };
  return <li className="card inbox-card call-card">
    <div className="card-head">
      <div className="inbox-chips"><span className="chip source-call"><SourceIcon source="call"/>Llamada</span>
        <span className="chip">{kinds[item.kind]}</span>
        {item.rule && <span className="chip">Regla: {item.rule}</span>}
        {item.turnState && <span className="chip">{turns[item.turnState]}</span>}</div>
      <span className="muted">{when(item.at)}</span>
    </div>
    {discreet ? <p className="muted">Texto de la llamada oculto en modo discreto.</p> : <>
      {item.reason && <p className="inbox-summary">Motivo: {item.reason}</p>}
      {item.text && <p className="inbox-summary">{item.text}</p>}
      {!item.reason && !item.text && <p className="muted">Sin texto guardado.</p>}</>}
    {problem && <p className="dictation-error" role="alert">{problem}</p>}
    <div className="inbox-actions">
      {pending ? <>
        <button type="button" className="button primary" onClick={() => onDecide('done')}>Hecho</button>
        <button type="button" className="button" onClick={() => onDecide('dismissed')}>Descartar</button>
        {item.canReview && <button type="button" className="button" disabled={busy} onClick={() => void review()}>Revisar la llamada</button>}
        {item.conversationId !== null && <button type="button" className="button" onClick={onOpenAssistant}>Abrir en el Asistente</button>}
      </> : <button type="button" className="button" onClick={() => onDecide('pending')}>Volver a Pendientes</button>}
    </div>
  </li>;
}

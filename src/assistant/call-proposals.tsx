import { useState } from 'react';
import { confirmCall, dismissProposal, previewCallProposal, type CallMode, type CallProposal } from '../api/core';
import { ActionButton } from '../ui/action-button';

type Shown = { id: string; proposal: CallProposal; state: 'open' | 'busy' | 'done' | 'dismissed'; result?: string; error?: string };

/** A notice or call Watson proposed for the user's phone: the exact text is shown and nothing leaves until one of the
 * buttons is pressed. A «sí» in the chat sends nothing. Each press asks the core for a one-use token of that exact text
 * and confirms it, so the text shown is the text that goes. */
export function useCallProposals() {
  const [list, setList] = useState<Shown[]>([]);
  const settle = (id: string, change: Partial<Shown>) => setList(all => all.map(p => p.id === id ? { ...p, ...change } : p));
  const send = async (id: string, mode: CallMode) => {
    settle(id, { state: 'busy', error: undefined });
    try {
      const preview = await previewCallProposal(id, mode);
      await confirmCall(preview.token);
      settle(id, { state: 'done', result: mode === 'call' ? 'Te están llamando.' : 'Aviso enviado al móvil.' });
    } catch (failure) { settle(id, { state: 'open', error: failure instanceof Error ? failure.message : 'No se pudo enviar al móvil.' }); }
  };
  const dismiss = (id: string) => { settle(id, { state: 'dismissed', result: 'Descartado: no se ha enviado nada.' }); void dismissProposal(id).catch(() => undefined); };
  return { list, send, dismiss, add: (id: string, proposal: CallProposal) => setList(all => all.some(p => p.id === id) ? all : [...all, { id, proposal, state: 'open' }]), clear: () => setList([]) };
}

export function CallProposals({ state }: { state: ReturnType<typeof useCallProposals> }) {
  if (!state.list.length) return null;
  return <>{state.list.map(({ id, proposal, state: phase, result, error }) => <article key={id} className="card note-proposal" aria-label="Aviso al móvil propuesto">
    <strong>{proposal.mode === 'call' ? 'Llamada al móvil propuesta' : 'Aviso al móvil propuesto'}</strong>
    <small className="muted">Nada sale hasta que pulses un botón. Solo viaja este texto, de nivel normal.</small>
    {proposal.reason && <small>{proposal.reason}</small>}
    <pre className="issue-body">{proposal.text}</pre>
    {phase === 'open' || phase === 'busy' ? <>
      {error && <p className="error" role="alert">{error}</p>}
      <span className="actions">
        <ActionButton icon="close" label="Descartar" disabled={phase === 'busy'} onClick={() => state.dismiss(id)}/>
        <ActionButton icon="send" label="Enviar al móvil" disabled={phase === 'busy'} onClick={() => void state.send(id, 'message')}/>
        <ActionButton icon="play" label="Llamarme ahora" tone="primary" disabled={phase === 'busy'} onClick={() => void state.send(id, 'call')}/>
      </span></> : <small className="ok-note" role="status">{result}</small>}
  </article>)}</>;
}

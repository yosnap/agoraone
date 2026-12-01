import { useEffect, useState } from 'react';
import { deleteAgentringGemini, getAgentringGemini, putAgentringGemini } from '../api/core';
import { ActionButton } from '../ui/action-button';

const message = (error: unknown) => error instanceof Error ? error.message : 'No se pudo hacer.';

export type GeminiSaved = boolean | null | 'unknown';

export const geminiStateLabel = (saved: GeminiSaved) => saved === null ? 'Comprobando…' : saved === 'unknown' ? 'No se pudo comprobar' : saved ? 'Guardada' : 'Falta';

/** Presentational part: the field, its Guardar button (apart, on the right) and the saved/missing state with «Olvidar». */
export function GeminiKeyView({ saved, value, busy, problem, onChange, onSave, onForget }: {
  saved: GeminiSaved; value: string; busy: boolean; problem: string; onChange: (value: string) => void; onSave: () => void; onForget: () => void;
}) {
  return <>
    <h4>Clave de Gemini (voz de las llamadas)</h4>
    <p className="muted">La voz de las llamadas la genera Gemini Live de Google: el audio de las llamadas va a Google. La clave se guarda solo en el Llavero,
      nunca vuelve a esta pantalla y solo la recibe el proceso de agentring cuando haces una llamada.</p>
    <p>Estado: <span className={`status-badge ${saved === true ? 'good' : 'paused'}`}>{geminiStateLabel(saved)}</span></p>
    <div className="field-row">
      <label className="field">{saved === true ? 'Cambiar la clave de Gemini' : 'Clave de Gemini'}
        <input type="password" autoComplete="off" spellCheck={false} value={value} placeholder={saved === true ? 'Hay una clave guardada' : 'Clave de la API de Gemini'}
          onChange={event => onChange(event.target.value)}/></label>
      <span className="actions">
        <ActionButton icon="check" tone="primary" label="Guardar clave" disabled={busy || !value.trim()} onClick={onSave}/>
        {saved === true && <ActionButton icon="close" label="Olvidar" disabled={busy} onClick={onForget}/>}
      </span>
    </div>
    {problem && <p role="alert" className="error">{problem}</p>}
  </>;
}

export function GeminiKey() {
  const [saved, setSaved] = useState<GeminiSaved>(null);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  useEffect(() => { getAgentringGemini().then(answer => setSaved(answer.saved), () => setSaved('unknown')); }, []);
  const act = async (work: () => Promise<{ saved: boolean }>) => {
    setBusy(true); setProblem('');
    try { setSaved((await work()).saved); setValue(''); } catch (error) { setProblem(message(error)); } finally { setBusy(false); }
  };
  return <GeminiKeyView saved={saved} value={value} busy={busy} problem={problem} onChange={setValue}
    onSave={() => void act(() => putAgentringGemini(value.trim()))} onForget={() => void act(deleteAgentringGemini)}/>;
}

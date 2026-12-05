import { useId, useState, type FormEvent } from 'react';
import { getLumaSettings, putLumaSettings, type LumaSettings } from '../api/client';
import { getPersonas, type ToneKey } from '../api/core';
import { DEFAULT_LUMA_NAME, DEFAULT_LUMA_TONE, LUMA_ABOUT_MAX, LUMA_NAME_MAX, lumaFormProblem, setLumaSettings } from '../data/luma-name';
import { Loading, LoadError } from '../ui/load-state';
import { useMountEffect } from '../ui/use-mount-effect';
import { ToneSelects } from './tone-selects';

const toneKeys = ['register', 'humor', 'length'] as const;
type Tone = Pick<LumaSettings, typeof toneKeys[number]>;
const toneOf = (found: LumaSettings): Tone => ({ register: found.register, humor: found.humor, length: found.length });

/** Settings › Asistente › Luma (Biblioteca): her name, how she talks (the same closed tone lists as Watson) and what
 * she should know about the user. The name shows across the app; the text goes to the model as data after her
 * rules, never as permission or instruction. Saving keeps a copy of the previous value. */
export function LumaSettingsCard() {
  const nameId = useId(), aboutId = useId();
  const [saved, setSaved] = useState<LumaSettings | null>(null);
  const [options, setOptions] = useState<Record<ToneKey, string[]> | null>(null);
  const [tone, setTone] = useState<Tone>(DEFAULT_LUMA_TONE);
  const [name, setName] = useState('');
  const [about, setAbout] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const show = (found: LumaSettings) => { setSaved(found); setTone(toneOf(found)); setName(found.name === DEFAULT_LUMA_NAME ? '' : found.name); setAbout(found.about); setLumaSettings(found); };
  const load = () => { setError(''); getLumaSettings().then(show).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudieron leer los ajustes de Luma.')); };
  useMountEffect(() => { load(); getPersonas().then(list => setOptions(list.tone)).catch(() => setError('No se pudieron leer las opciones de tono.')); });
  const send = async (nextName: string, nextAbout: string, nextTone: Tone, said: string) => {
    const problem = lumaFormProblem(nextName, nextAbout);
    if (problem) { setError(problem); setNote(''); return; }
    setBusy(true); setError(''); setNote('');
    try { show(await putLumaSettings({ name: nextName.trim(), about: nextAbout.trim(), ...nextTone })); setNote(said); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar.'); }
    finally { setBusy(false); }
  };
  const submit = (event: FormEvent) => { event.preventDefault(); void send(name, about, tone, 'Guardado. Se ha guardado una copia de lo anterior.'); };
  if (!saved) return <article className="card" aria-labelledby="luma-settings-title"><h2 id="luma-settings-title">Luma (Biblioteca)</h2>{error ? <LoadError message={error} onRetry={load}/> : <Loading label="Leyendo los ajustes de Luma"/>}</article>;
  const changed = name.trim() !== (saved.name === DEFAULT_LUMA_NAME ? '' : saved.name) || about.trim() !== saved.about || toneKeys.some(key => tone[key] !== saved[key]);
  const isDefault = (!saved.name || saved.name === DEFAULT_LUMA_NAME) && !saved.about && toneKeys.every(key => saved[key] === DEFAULT_LUMA_TONE[key]);
  return <article className="card" aria-labelledby="luma-settings-title">
    <h2 id="luma-settings-title">Luma (Biblioteca)</h2>
    <p className="muted">Cámbiale el nombre, el registro, el humor y la extensión, y cuéntale lo que debe saber de ti. Sigue sin herramientas ni permisos: lo que escribas aquí es solo información para que responda mejor.</p>
    <form className="stack" onSubmit={submit}>
      <label className="field" htmlFor={nameId}>Nombre<input id={nameId} value={name} maxLength={LUMA_NAME_MAX} placeholder={DEFAULT_LUMA_NAME} onChange={event => setName(event.target.value)} disabled={busy}/></label>
      <small className="muted">{Array.from(name).length}/{LUMA_NAME_MAX} · vacío vuelve a «{DEFAULT_LUMA_NAME}». Se muestra en el chat, la paleta de órdenes y los rótulos.</small>
      {options && <ToneSelects keys={toneKeys} options={options} values={tone} idPrefix="luma-tone" disabled={busy} onChange={(key, value) => setTone(previous => ({ ...previous, [key]: value }))}/>}
      <small className="muted">El tono cambia la forma de hablar, nunca las cifras, los avisos ni las confirmaciones.</small>
      <label className="field" htmlFor={aboutId}>Sobre ella<textarea id={aboutId} rows={6} value={about} maxLength={LUMA_ABOUT_MAX} placeholder="Cómo quieres que te trate, qué idioma o tono prefieres, a qué te dedicas…" onChange={event => setAbout(event.target.value)} disabled={busy}/></label>
      <small className="muted" aria-live="polite">{Array.from(about).length}/{LUMA_ABOUT_MAX} caracteres. Se envía al modelo como dato, después de sus reglas.</small>
      {error && <p className="error" role="alert">{error}</p>}
      {note && <p role="status">{note}</p>}
      <div className="actions" style={{ display: 'flex', gap: 12, justifyContent: 'flex-end', marginTop: 12 }}>
        {!isDefault && <button type="button" className="button" disabled={busy} onClick={() => { setName(''); setAbout(''); setTone(DEFAULT_LUMA_TONE); void send('', '', DEFAULT_LUMA_TONE, 'Restablecido a los valores por defecto. Se ha guardado una copia de lo anterior.'); }}>Restablecer</button>}
        <button type="submit" className="button primary" disabled={busy || !changed || !options}>{busy ? 'Guardando…' : 'Guardar'}</button>
      </div>
    </form>
  </article>;
}

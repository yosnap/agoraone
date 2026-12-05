import { useId, useState, type FormEvent } from 'react';
import { getLumaSettings, putLumaSettings } from '../api/client';
import { DEFAULT_LUMA_NAME, LUMA_ABOUT_MAX, LUMA_NAME_MAX, lumaFormProblem, setLumaSettings } from '../data/luma-name';
import { Loading, LoadError } from '../ui/load-state';
import { useMountEffect } from '../ui/use-mount-effect';

/** Settings › Biblioteca: Luma's name and what she should know about the user. The name shows across the app; the
 * text goes to the model as data after her rules, never as permission or instruction. Saving keeps a copy of the
 * previous value. */
export function BibliotecaSettingsCard() {
  const nameId = useId(), aboutId = useId();
  const [saved, setSaved] = useState<{ name: string; about: string } | null>(null);
  const [name, setName] = useState('');
  const [about, setAbout] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const show = (found: { name: string; about: string }) => { setSaved(found); setName(found.name === DEFAULT_LUMA_NAME ? '' : found.name); setAbout(found.about); setLumaSettings(found); };
  const load = () => { setError(''); getLumaSettings().then(show).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudieron leer los ajustes de Luma.')); };
  useMountEffect(() => { load(); });
  const send = async (nextName: string, nextAbout: string, said: string) => {
    const problem = lumaFormProblem(nextName, nextAbout);
    if (problem) { setError(problem); setNote(''); return; }
    setBusy(true); setError(''); setNote('');
    try { show(await putLumaSettings({ name: nextName.trim(), about: nextAbout.trim() })); setNote(said); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar.'); }
    finally { setBusy(false); }
  };
  const submit = (event: FormEvent) => { event.preventDefault(); void send(name, about, 'Guardado. Se ha guardado una copia de lo anterior.'); };
  if (!saved) return <article className="card" aria-labelledby="luma-settings-title"><h2 id="luma-settings-title">Luma</h2>{error ? <LoadError message={error} onRetry={load}/> : <Loading label="Leyendo los ajustes de Luma"/>}</article>;
  const changed = name.trim() !== (saved.name === DEFAULT_LUMA_NAME ? '' : saved.name) || about.trim() !== saved.about;
  return <article className="card" aria-labelledby="luma-settings-title">
    <h2 id="luma-settings-title">Luma, la asistente de la biblioteca</h2>
    <p className="muted">Cámbiale el nombre y cuéntale lo que debe saber de ti. Sigue sin herramientas ni permisos: lo que escribas aquí es solo información para que responda mejor.</p>
    <form className="stack" onSubmit={submit}>
      <label className="field" htmlFor={nameId}>Nombre<input id={nameId} value={name} maxLength={LUMA_NAME_MAX} placeholder={DEFAULT_LUMA_NAME} onChange={event => setName(event.target.value)} disabled={busy}/></label>
      <small className="muted">{Array.from(name).length}/{LUMA_NAME_MAX} · vacío vuelve a «{DEFAULT_LUMA_NAME}». Se muestra en el chat, la paleta de órdenes y los rótulos.</small>
      <label className="field" htmlFor={aboutId}>Sobre ella<textarea id={aboutId} rows={6} value={about} maxLength={LUMA_ABOUT_MAX} placeholder="Cómo quieres que te trate, qué idioma o tono prefieres, a qué te dedicas…" onChange={event => setAbout(event.target.value)} disabled={busy}/></label>
      <small className="muted" aria-live="polite">{Array.from(about).length}/{LUMA_ABOUT_MAX} caracteres. Se envía al modelo como dato, después de sus reglas.</small>
      {error && <p className="error" role="alert">{error}</p>}
      {note && <p role="status">{note}</p>}
      <div className="actions" style={{ display: 'flex', gap: 12, justifyContent: 'flex-end', marginTop: 12 }}>
        <button type="button" disabled={busy || (!saved.name || saved.name === DEFAULT_LUMA_NAME) && !saved.about} onClick={() => { setName(''); setAbout(''); void send('', '', 'Restablecido a los valores por defecto. Se ha guardado una copia de lo anterior.'); }}>Restablecer</button>
        <button type="submit" className="primary" disabled={busy || !changed}>{busy ? 'Guardando…' : 'Guardar'}</button>
      </div>
    </form>
  </article>;
}

import { ModernSelect } from '../ui/modern-select';
import type { ToneKey } from '../api/core';

const toneNames: Record<ToneKey, string> = { register: 'Registro', humor: 'Humor', length: 'Extensión', address: 'Tratamiento', language: 'Idioma' };
const toneValues: Record<string, string> = {
  cercano: 'Cercano', elegante: 'Elegante', culto: 'Culto', ninguno: 'Sin humor', ligero: 'Ligero', comico: 'Cómico',
  escueto: 'Escueto', detallado: 'Detallado', tu: 'De tú', usted: 'De usted', es: 'Español', en: 'Inglés', auto: 'El del usuario',
};

/** The tone choices of an assistant, from the closed lists the server offers; Watson and Luma share them. */
export function ToneSelects<K extends ToneKey>({ keys, options, values, idPrefix, disabled, onChange }: {
  keys: readonly K[]; options: Record<ToneKey, string[]>; values: Record<K, string>; idPrefix: string; disabled?: boolean;
  onChange: (key: K, value: string) => void;
}) {
  return <div className="tone-grid">{keys.map(key => <div key={key} className="field"><label htmlFor={`${idPrefix}-${key}`}>{toneNames[key]}</label>
    <ModernSelect id={`${idPrefix}-${key}`} value={values[key]} disabled={disabled} onChange={value => onChange(key, value)}
      options={options[key].map(value => ({ value, label: toneValues[value] ?? value }))}/></div>)}</div>;
}

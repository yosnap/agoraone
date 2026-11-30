import type { KeyboardEvent } from 'react';

/** Search box above the conversation list; the parent debounces the typing and owns the applied query. */
export function ConversationSearch({ value, onChange, onClear }: { value: string; onChange: (value: string) => void; onClear: () => void }) {
  const keys = (event: KeyboardEvent<HTMLInputElement>) => { if (event.key === 'Escape' && value) { event.preventDefault(); onClear(); } };
  return <div className="assistant-search" role="search">
    <input type="search" value={value} maxLength={200} placeholder="Buscar en las conversaciones" aria-label="Buscar en las conversaciones"
      autoComplete="off" onChange={event => onChange(event.target.value)} onKeyDown={keys}/>
    {value && <button type="button" className="button" onClick={onClear}>Borrar</button>}
  </div>;
}

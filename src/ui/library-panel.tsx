import { useEffect, useState } from 'react';
import { listDocuments, readDocument, type DocumentSource, type LibraryDocument, type Status, type CatalogEntry } from '../api/client';
import { ChatPanel, type ChatState } from './chat-panel';
import { DocumentImport } from './document-import';
import { useLumaName } from '../data/luma-name';
import { DocumentActions } from './document-actions';
import { DocumentReader } from './document-reader';
import { ConsultWith, type ConsultTarget } from './consult-with';
import './library.css';

export function LibraryPanel({ status, onConnected, inside, onEnter, tab, onTab, document, onDetach, kind, onKind, targets, onConsult, onChanged, onChatState }: {
  status: Status | null; onConnected: () => void; inside: boolean; onEnter: () => void;
  tab: 'chat' | 'documents'; onTab: (tab: 'chat' | 'documents') => void;
  kind: CatalogEntry['kind'] | null; onKind: (kind: CatalogEntry['kind'] | null) => void;
  document?: DocumentSource; onDetach: () => void; targets: ConsultTarget[];
  onConsult: (document: DocumentSource, target: string) => void; onChanged: (id: string, document?: DocumentSource) => void;
  onChatState?: (state: ChatState) => void;
}) {
  const lumaName = useLumaName();
  const [catalog, setCatalog] = useState<CatalogEntry[]>([]);
  const [query, setQuery] = useState('');
  const [reading, setReading] = useState<LibraryDocument | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let active = true;
    listDocuments().then(data => { if (active) setCatalog(data.documents); })
      .catch(() => { if (active) setError('No se pudo cargar el catálogo. Comprueba el backend.'); });
    return () => { active = false; };
  }, []);
  async function open(id: string) {
    setLoading(true); setError(''); setNotice(''); setReading(null);
    try { setReading(await readDocument(id)); onTab('chat'); }
    catch (e) { setError(e instanceof Error ? e.message : 'No se pudo leer el documento.'); }
    finally { setLoading(false); }
  }
  const visible = catalog.filter(item => (!kind || item.kind === kind) && item.title.toLocaleLowerCase('es').includes(query.toLocaleLowerCase('es')));
  return <div className="library-panel">
    {!inside && <button className="enter-library" onClick={onEnter}>Entrar en la biblioteca →</button>}
    <nav className="library-tabs" aria-label="Panel de biblioteca">
      <button aria-pressed={tab === 'chat'} onClick={() => onTab('chat')}>Conversación</button>
      <button aria-pressed={tab === 'documents'} onClick={() => onTab('documents')}>Documentos</button>
    </nav>
    <div className="chat-slot" style={{ display: tab === 'chat' ? 'flex' : 'none' }}>
      <ChatPanel status={status} onConnected={onConnected} document={document} onDetach={onDetach} onState={onChatState}/>
    </div>
    {tab === 'documents' && <section className="library-reader" aria-label="Catálogo de biblioteca">
      <DocumentImport onImported={document => {
        setCatalog(items => [...items, { id: document.id, title: document.title, kind: 'private' }]);
        setQuery(''); setReading(document); setError(''); onTab('chat');
      }}/>
      <p className="library-permissions">Consulta con {lumaName} o un perfil · {catalog.filter(item => item.kind === 'example').length} ejemplos · {catalog.filter(item => item.kind === 'private').length} documentos propios</p>
      {kind && <p className="library-permissions" role="status">Mostrando solo {kind === 'private' ? 'tus documentos' : 'los documentos de ejemplo'} · <button type="button" onClick={() => onKind(null)}>Ver todo el catálogo</button></p>}
      <label htmlFor="document-search">Buscar por título</label>
      <input id="document-search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Buscar en la biblioteca…"/>
      <div className="document-list">{visible.map(item =>
        <button key={item.id} disabled={loading} aria-pressed={reading?.id === item.id} onClick={() => open(item.id)}>{item.title}<span>{item.kind === 'private' ? 'Propio' : 'Ejemplo'} ↗</span></button>)}</div>
      {catalog.length > 0 && visible.length === 0 && <p>No hay títulos coincidentes.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {loading && <p role="status">Leyendo documento…</p>}
    </section>}
    {reading && <DocumentReader document={reading} onClose={() => setReading(null)}>
      {catalog.some(item => item.id === reading.id && item.kind === 'private') && <DocumentActions key={reading.id} document={reading} onRenamed={updated => {
        setReading(updated); setCatalog(items => items.map(item => item.id === updated.id ? { ...item, title: updated.title } : item));
        onChanged(updated.id, updated);
        setNotice('Nombre actualizado. El contenido y el original no han cambiado.');
      }} onDeleted={() => {
        setCatalog(items => items.filter(item => item.id !== reading.id));
        onChanged(reading.id);
        setReading(null); setNotice('Copia eliminada de la biblioteca. El original y las conversaciones se conservan.');
      }}/>}
      <ConsultWith what="este documento" targets={targets} onConsult={target => onConsult(reading, target)}/>
    </DocumentReader>}
  </div>;
}

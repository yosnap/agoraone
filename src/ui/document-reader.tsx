import type { ReactNode } from 'react';
import type { LibraryDocument } from '../api/client';

/** A wide reader beside the panel: the whole text of a library document with its own scroll, so it can be read
 * while the conversation stays next to it. Read-only; what is sent to a chat is still decided with «Consultar con». */
export function DocumentReader({ document, onClose, children }: { document: LibraryDocument; onClose: () => void; children?: ReactNode }) {
  return <section className="document-reader" aria-label={`Lectura de ${document.title}`}>
    <header>
      <div><h3>{document.title}</h3><small>ID: {document.id} · versión {document.revision.slice(0, 8)}</small></div>
      <button type="button" onClick={onClose}>Cerrar</button>
    </header>
    <pre tabIndex={0}>{document.content}</pre>
    {children && <footer>{children}</footer>}
  </section>;
}

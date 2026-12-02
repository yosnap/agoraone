import { useRef, useState } from 'react';
import { chooseRepoFolder, getRepoFolders, removeRepoFolder, type RepoFolder } from '../api/central-alerts';
import { LoadError } from '../ui/load-state';

/** Local folder of each repository of the projects: used by «Abrir en VS Code» and the notes in repositories, with Orca as the fallback. */
export function RepoFolders() {
  const [repos, setRepos] = useState<RepoFolder[] | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const asked = useRef(false);
  const run = async (repo: string, work: () => Promise<{ repos: RepoFolder[] }>) => {
    setBusy(repo); setError('');
    try { setRepos((await work()).repos); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar la carpeta.'); }
    finally { setBusy(''); }
  };
  if (!asked.current) { asked.current = true; getRepoFolders().then(data => setRepos(data.repos)).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudieron leer los repositorios.')); }
  return <section aria-labelledby="repo-folders-title">
    <h3 id="repo-folders-title">Carpeta local de cada repositorio</h3>
    <p className="muted">Para «Abrir en VS Code» y las notas en repositorios. Si no eliges una, se usa la de Orca. La carpeta debe ser una copia de ese repositorio (con su remoto origin).</p>
    {error && <LoadError message={error}/>}
    {repos && repos.length === 0 && <p className="muted">Ningún proyecto de Central tiene repositorio.</p>}
    <ul className="plain-list">{(repos ?? []).map(item => <li key={item.repo} className="field-row">
      <span><strong>{item.repo}</strong> <span className="muted">· {item.projects.join(', ')}</span><br/><span className="muted">{item.path ?? 'Sin carpeta elegida (se usa Orca)'}</span></span>
      <span className="field-actions">
        <button type="button" className="button" disabled={busy !== ''} onClick={() => void run(item.repo, () => chooseRepoFolder(item.repo))}>{item.path ? 'Cambiar carpeta' : 'Elegir carpeta'}</button>
        {item.path && <button type="button" className="button" disabled={busy !== ''} onClick={() => void run(item.repo, () => removeRepoFolder(item.repo))}>Quitar</button>}
      </span>
    </li>)}</ul>
  </section>;
}

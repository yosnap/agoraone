import { useRef, useState } from 'react';
import { chooseRepoFolder, getRepoFolders, removeRepoFolder, type RepoFolder } from '../api/central-alerts';
import { LoadError } from '../ui/load-state';

const FILTER_FROM = 8;

/** Local folder of each repository of the projects: used by «Abrir en VS Code» and the notes in repositories, with Orca as the fallback. */
export function RepoFolders() {
  const [repos, setRepos] = useState<RepoFolder[] | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const asked = useRef(false);
  const run = async (repo: string, work: () => Promise<{ repos: RepoFolder[] }>) => {
    setBusy(repo); setError('');
    try { setRepos((await work()).repos); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar la carpeta.'); }
    finally { setBusy(''); }
  };
  if (!asked.current) { asked.current = true; getRepoFolders().then(data => setRepos(data.repos)).catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudieron leer los repositorios.')); }
  const all = repos ?? [];
  const own = all.filter(item => item.path).length;
  const wanted = query.trim().toLowerCase();
  const shown = wanted ? all.filter(item => [item.repo, ...item.projects].some(text => text.toLowerCase().includes(wanted))) : all;
  return <section aria-labelledby="repo-folders-title" className="repo-folders">
    <h3 id="repo-folders-title">Carpeta local de cada repositorio</h3>
    <p className="muted">Para «Abrir en VS Code» y las notas en repositorios. Si no eliges una, se usa la de Orca. La carpeta debe ser una copia de ese repositorio (con su remoto origin).</p>
    {error && <LoadError message={error}/>}
    {repos && repos.length === 0 && <p className="muted">Ningún proyecto de Central tiene repositorio.</p>}
    {all.length > 0 && <div className="repo-folders-bar">
      {all.length >= FILTER_FROM && <input type="search" value={query} maxLength={120} placeholder="Filtrar por repositorio o proyecto" aria-label="Filtrar repositorios"
        autoComplete="off" onChange={event => setQuery(event.target.value)}/>}
      <span className="muted">{own} con carpeta propia · {all.length - own} usan Orca</span>
    </div>}
    {all.length > 0 && shown.length === 0 && <p className="muted">Ningún repositorio coincide con «{query.trim()}».</p>}
    {shown.length > 0 && <ul className="repo-folders-list">{shown.map(item => {
      const [owner, name] = item.repo.includes('/') ? [item.repo.slice(0, item.repo.indexOf('/') + 1), item.repo.slice(item.repo.indexOf('/') + 1)] : ['', item.repo];
      return <li key={item.repo}>
        <span className="repo-folders-name">
          <span><span className="muted">{owner}</span><strong>{name}</strong></span>
          {item.projects.length > 0 && <small className="muted">{item.projects.join(' · ')}</small>}
        </span>
        <span className="repo-folders-path">
          {item.path ? <><span className="chip good">Propia</span><code title={item.path}>{item.path}</code></> : <><span className="chip">Orca</span><span className="muted">Sin carpeta elegida</span></>}
        </span>
        <span className="actions">
          <button type="button" className="button" disabled={busy !== ''} onClick={() => void run(item.repo, () => chooseRepoFolder(item.repo))}>{item.path ? 'Cambiar' : 'Elegir carpeta'}</button>
          {item.path && <button type="button" className="button" disabled={busy !== ''} onClick={() => void run(item.repo, () => removeRepoFolder(item.repo))}>Quitar</button>}
        </span>
      </li>;
    })}</ul>}
  </section>;
}

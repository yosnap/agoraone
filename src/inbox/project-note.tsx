import { useRef, useState } from 'react';
import { useAssistantName } from '../assistant/assistant-name';
import { createVaultNote, getHermesCatalog, listVaultNotes } from '../api/client';
import { createRepoNote, decideChat, decideInbox, type InboxState, type MailSources } from '../api/core';
import { getClients, type DirectoryClient } from '../api/clients';
import { OrcaLaunch } from '../orca/orca-launch';
import { clientProjects, useOrcaProjects } from '../orca/orca-projects';
import { LoadError, Loading } from '../ui/load-state';
import { ModernSelect } from '../ui/modern-select';
import { VaultFolderBrowser } from '../ui/vault-folder-browser';
import { attachmentsSection, noteContent, noteTitle, projectsBase, withLevel } from './project-note-text';
import { attachmentName, type CardOrigin } from './inbox-cards';
import { filesSection, NoteFiles, saveFiles, type Chosen } from './note-files';
import { RepoFolderPicker } from './repo-note';
import { ActionButton } from '../ui/action-button';
import { hereLabel } from '../ui/platform';
import { useMountEffect } from '../ui/use-mount-effect';

type Vault = { id: string; name: string; folders: string[] };
const NO_PROJECT = '';
type Saved = { repo: string; root: string; path: string };
/** Marks the card of the note's origin, mail or conversation (their ids are different spaces). */
export const decideOrigin = (origin: CardOrigin, state: InboxState) => origin.kind === 'chat' ? decideChat(origin.id, state) : decideInbox(origin.id, state);
const decide = decideOrigin;
/** The note for the repository, tied to its card by kind and id (never a conversation's id as a mail's). */
export const repoNoteRequest = (origin: CardOrigin, note: { client: string; project: string; folder: string; title: string; content: string }) =>
  ({ ...note, source: { kind: origin.kind, id: origin.id } });

/** «Añadir a la nota del proyecto»: a client's mail or WhatsApp conversation becomes one new note in the vault. The client and project
 * come from the user's clients, Central's and their own (the mail's own preselected), the folder is browsed to (the client's folder suggested, any
 * other reachable, a new one inside an existing one), and the user can change the title and the whole text.
 * Nothing is written until «Crear la nota»; no existing note is ever changed. The card then goes to «Hechos».
 * A note to act on can instead go to the local copy of the project's repository that Orca has (user's decision,
 * 17/11/2026): a new file only, no commit, and then «Llevar a Orca…» hands it to an agent. */
export function ProjectNote({ origin: item, onDone, onCancel }: { origin: CardOrigin; onDone: (note: string) => void; onCancel: () => void }) {
  const mail = item.kind === 'mail';  // only a mail has files to save next to the note; a conversation's are only listed
  const assistant = useAssistantName();
  const [vaults, setVaults] = useState<Vault[] | null>(null);
  const [vaultId, setVaultId] = useState('');
  const [client, setClient] = useState(item.client?.name ?? '');
  const [project, setProject] = useState(item.client?.projects[0] ?? NO_PROJECT);
  const [folder, setFolder] = useState<string | null>(null);  // null: the browser is still suggesting one
  const [browser, setBrowser] = useState(0);  // a new browser (and suggestion) when the client changes and the folder was not chosen
  const [central, setCentral] = useState<DirectoryClient[]>([]);  // the user's clients, Central's and their own
  const [place, setPlace] = useState<'vault' | 'repo'>('vault');
  const [repoFolder, setRepoFolder] = useState<string | null>(null);
  const [saved, setSaved] = useState<Saved | null>(null);
  const [orca, setOrca] = useState(false);
  const orcaChoices = useOrcaProjects();
  const [sources, setSources] = useState<MailSources | null>(null);
  const [chosen, setChosen] = useState<Chosen>({ parts: [], urls: [] });
  const filesDone = useRef(new Set<string>());  // saved already: a retry does not save them twice
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [touched, setTouched] = useState({ title: false, content: false, folder: false });
  // The note already exists (only marking the card failed): trying again must not create it twice.
  const [made, setMade] = useState<{ folder: string; title: string } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const vault = vaults?.find(v => v.id === vaultId);
  const known = central.find(c => c.name === client);
  // The repository only for a project already in Orca, and never for a private or «solo en este Mac» mail.
  const repoOk = item.confidentiality === 'normal' && orcaChoices.some(c => c.client === client && c.project === project);
  const where = saved ? 'repo' : repoOk ? place : 'vault';  // once in the repository, never a second note elsewhere
  const projects = known ? known.projects.map(p => p.name) : item.client?.projects ?? [];
  // Fills in what the user has not written by hand: the text follows the project; the folder (and with it the
  // title) follows the client until the user picks one.
  const suggest = (name: string, chosen: string) => {
    if (!touched.folder) { setFolder(null); setBrowser(n => n + 1); if (!touched.title) setTitle(noteTitle(name || 'Cliente', item.subject, item.sentAt)); }
    if (!touched.content) setContent(noteContent(item, chosen || null));
  };
  const pickFolder = (next: string) => {
    if (folder !== null) setTouched({ ...touched, folder: true });  // the first one is the browser's own suggestion
    setFolder(next);
    if (!touched.title) setTitle(noteTitle(next || client || 'Cliente', item.subject, item.sentAt));
  };
  useMountEffect(() => {
    void getClients().then(found => setCentral(found.clients)).catch(() => undefined);  // unreadable: the mail's own client is still offered
    (async () => {
      const catalog = await getHermesCatalog();
      const found: Vault[] = [];
      for (const v of (catalog.vaults ?? []).filter(v => v.available)) {
        try { found.push({ id: v.id, name: v.name, folders: [...new Set((await listVaultNotes(v.id)).notes.map(n => n.folder))] }); } catch { /* an unreadable vault is left out */ }
      }
      const preferred = found.find(v => projectsBase(v.folders)) ?? found[0];
      setVaults(found);
      if (preferred) setVaultId(preferred.id);
      setContent(noteContent(item, project || null));
      // A title even without a vault (a note only for the repository); the vault's folder suggestion replaces it.
      setTitle(current => current || noteTitle(client || 'Cliente', item.subject, item.sentAt));
    })().catch(failure => setError(failure instanceof Error ? failure.message : 'No se pudieron leer los vaults.'));
  });

  const clientOptions = [...new Set([...central.map(c => c.name), ...(item.client ? [item.client.name] : [])])]
    .sort((a, b) => a.localeCompare(b, 'es')).map(name => ({ value: name, label: name }));
  const chooseClient = (name: string) => {
    const next = central.find(c => c.name === name)?.projects.map(p => p.name) ?? (name === item.client?.name ? item.client.projects : []);
    const chosen = next.includes(project) ? project : next[0] ?? NO_PROJECT;
    setClient(name); setProject(chosen); setRepoFolder(null); suggest(name, chosen);
  };
  const extra = mail ? filesSection(sources, chosen, title, where === 'repo') : attachmentsSection(item.attachments, attachmentName);
  const problems = (failed: string[]) => failed.length ? ` No se pudieron guardar ${failed.length === 1 ? 'un archivo' : `${failed.length} archivos`}: ${failed.join('; ')}.` : '';
  const create = async () => {
    if (where === 'repo') return saveInRepo();
    if (!vault || folder === null) return;
    setBusy(true); setError('');
    try {
      const note = made ?? await createVaultNote(vault.id, folder, title.trim(), withLevel(content + extra, item.confidentiality));
      setMade(note);
      const failed = mail && sources ? await saveFiles(item.id, sources, chosen, title, { kind: 'vault', vaultId: vault.id, folder: note.folder }, filesDone.current) : [];
      if (failed.length) { setError(`La nota está creada.${problems(failed)}`); return; }  // the card stays: retry, or finish without them
      await decide(item, 'done');
      onDone(`Nota creada en ${note.folder}: «${note.title}»${filesDone.current.size ? `, con ${filesDone.current.size === 1 ? 'un archivo' : `${filesDone.current.size} archivos`} al lado` : ''}. La tarjeta pasa a «Hechos».`);
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo crear la nota.'); }
    finally { setBusy(false); }
  };
  const saveInRepo = async () => {
    if (repoFolder === null) return;
    setBusy(true); setError('');
    try {
      const note = saved ?? await createRepoNote(repoNoteRequest(item, { client, project, folder: repoFolder, title: title.trim(), content: content + extra }));
      setSaved(note);
      const failed = mail && sources ? await saveFiles(item.id, sources, chosen, title, { kind: 'repo', client, project, folder: note.path.split('/').slice(0, -1).join('/') }, filesDone.current) : [];
      if (failed.length) { setError(`La nota está guardada.${problems(failed)}`); return; }
      await decide(item, 'done');
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo guardar la nota en el repositorio.'); }
    finally { setBusy(false); }
  };
  const finish = async () => {  // the note exists; the files that failed are left out
    setBusy(true);
    try { await decide(item, 'done'); setError(''); if (!saved) onDone(`Nota creada${made ? ` en ${made.folder}: «${made.title}»` : ''}. La tarjeta pasa a «Hechos».`); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'No se pudo marcar la tarjeta.'); }
    finally { setBusy(false); }
  };
  const repoMessage = saved && `Nota guardada en ${saved.repo} › ${saved.path} (sin commit). La tarjeta pasa a «Hechos».`;

  if (vaults === null && !error) return <Loading label="Buscando la carpeta del cliente en el vault" lines={2}/>;
  if (vaults?.length === 0 && !repoOk) return <p className="muted">No hay ningún vault de Obsidian disponible.</p>;
  if (saved && !busy && !error) return <div className="project-note" role="status">
    <p className="ok-note">{repoMessage}{filesDone.current.size ? ` Con ${filesDone.current.size === 1 ? 'un archivo' : `${filesDone.current.size} archivos`} al lado.` : ''}</p>
    {orca ? <OrcaLaunch choices={clientProjects(orcaChoices, client)} client={client} project={project} source={{ kind: 'project' }}
        task={`Lee la nota ${saved.root}/${saved.path} (está en la copia principal del repositorio, sin commit) y haz lo que plantea.`} onClose={() => setOrca(false)}/>
      : <div className="inbox-actions">
          <button type="button" className="button primary" onClick={() => setOrca(true)}>Llevar a Orca…</button>
          <ActionButton icon="close" label="Cerrar" onClick={() => onDone(repoMessage ?? '')}/>
        </div>}
  </div>;
  return <form className="project-note" aria-label="Añadir a la nota del proyecto" onSubmit={event => { event.preventDefault(); void create(); }}>
    {repoOk && !saved && <div className="segmented" role="group" aria-label="Dónde se guarda">
      <button type="button" aria-pressed={where === 'vault'} onClick={() => setPlace('vault')}>Vault (información)</button>
      <button type="button" aria-pressed={where === 'repo'} onClick={() => setPlace('repo')}>Repositorio del proyecto (para actuar)</button>
    </div>}
    <div className="project-note-grid">
      {where === 'vault' && (vaults?.length ?? 0) > 1 && <label className="field">Vault<ModernSelect value={vaultId} options={(vaults ?? []).map(v => ({ value: v.id, label: v.name }))}
        onChange={value => { setVaultId(value); setFolder(null); setTouched({ ...touched, folder: false }); }}/></label>}
      {clientOptions.length > 0
        ? <label className="field">Cliente<ModernSelect value={client} options={client && !clientOptions.some(o => o.value === client) ? [{ value: client, label: client }, ...clientOptions] : clientOptions}
            onChange={chooseClient}/></label>
        : <label className="field">Cliente<input value={client} maxLength={80} onChange={event => setClient(event.target.value)} onBlur={() => suggest(client, project)}/></label>}
      {projects.length > 0 && <label className="field">Proyecto<ModernSelect value={project}
        options={[...projects.map(p => ({ value: p, label: p })), { value: NO_PROJECT, label: 'Sin proyecto concreto' }]}
        onChange={value => { setProject(value); setRepoFolder(null); if (!touched.content) setContent(noteContent(item, value || null)); }}/></label>}
    </div>
    {where === 'repo' && <div className="field"><span>Carpeta del repositorio</span><RepoFolderPicker key={`${client}|${project}`} client={client} project={project}
      value={repoFolder} onChange={(from, of, next) => { if (from === client && of === project) setRepoFolder(next); }}/></div>}
    {where === 'vault' && vault && <div className="field"><span>Carpeta</span><VaultFolderBrowser key={`${vault.id}|${browser}`} vaultId={vault.id} vaultName={vault.name}
      client={client.trim() || null} value={folder} onChange={(from, next) => { if (from === vault.id) pickFolder(next); }}/></div>}
    <label className="field">Título<input value={title} maxLength={200} required disabled={Boolean(made || saved)} onChange={event => { setTitle(event.target.value); setTouched({ ...touched, title: true }); }}/></label>
    <label className="field">Texto de la nota<textarea value={content} rows={12} onChange={event => { setContent(event.target.value); setTouched({ ...touched, content: true }); }}/></label>
    {mail && <NoteFiles itemId={item.id} chosen={chosen} locked={Boolean(made || saved)} onChange={setChosen} onSources={setSources}/>}
    {extra && <details><summary>Se añade al final de la nota</summary><pre className="note-extra">{extra.trim()}</pre></details>}
    {item.confidentiality !== 'normal' && <p className="muted">{mail ? 'El correo es' : 'La conversación es'} {item.confidentiality === 'private' ? (mail ? 'privado' : 'privada') : `solo de ${hereLabel}`}: la nota se guarda marcada igual
      («confidencialidad: {item.confidentiality === 'private' ? 'privado' : 'solo-local'}»), y ni {assistant} ni ningún modelo remoto la leerán.</p>}
    {made && <p className="muted">La nota ya está creada; falta marcar la tarjeta como hecha.</p>}
    {where === 'repo' ? <p className="muted">Se crea un archivo nuevo, «{title.trim() || '…'}.md», en {[`${client} · ${project}`, ...(repoFolder ? repoFolder.split('/') : ['(raíz)'])].join(' › ')}, sin commit ni push. No se cambia ni se borra ningún archivo del repositorio.</p>
    : <p className="muted">Se crea una nota nueva, «{title.trim() || '…'}.md»{vault && folder !== null ? ` en ${[vault.name, ...(folder ? folder.split('/') : ['(raíz)'])].join(' › ')}` : ''}{vault && folder && !vault.folders.some(f => f === folder || f.startsWith(`${folder}/`)) ? ', una carpeta nueva que se crea con ella' : ''}. No se cambia ninguna nota que ya exista.</p>}
    {error && <LoadError message={error}/>}
    <div className="inbox-actions">
      {where === 'repo'
        ? <button type="submit" className="button primary" disabled={busy || repoFolder === null || !title.trim()}>{busy ? 'Guardando…' : saved ? 'Reintentar' : 'Guardar en el repositorio'}</button>
        : <button type="submit" className="button primary" disabled={busy || !vault || folder === null || !title.trim()}>{busy ? 'Creando…' : made ? 'Reintentar' : 'Crear la nota'}</button>}
      {(made || saved) && error && <button type="button" className="button" disabled={busy} onClick={() => void finish()}>Terminar sin esos archivos</button>}
      <ActionButton icon="close" label="Cancelar" disabled={busy} onClick={onCancel}/>
    </div>
  </form>;
}

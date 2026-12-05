import { FOCUS_FOR, useOfficeFocus } from './office/office-focus';
import { Component, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { catalogPlaces, servicePlaces } from './data/city';
import { lumaFooter } from './ui/hermes-commit-notice';
import { ChatExpandContext, escapeShrinksChat, expandedFor } from './ui/chat-expand';
import { useKeyedEffect } from './ui/use-mount-effect';
import { consultTargetsFor, useLoadLumaSettings, useLumaName } from './data/luma-name';
import { getHermesCatalog, type Status, type DocumentSource, type CatalogEntry } from './api/client';
import { LibraryPanel } from './ui/library-panel';
import { HermesPanel, type ProfileTab } from './ui/hermes-panel';
import { sceneCopy } from './ui/scene-copy';
import { systemTag } from './ui/platform';
import type { ProfileRoom, RoomStation } from './world/profile-interior';
import { ResourcePanel } from './ui/resource-panel';
import { IntegrationsPanel } from './ui/integrations-panel';
import { serviceGroups } from './data/service-groups';
import type { HermesCatalog } from '../shared/hermes-catalog';
import './ui/hermes-catalog.css';
import { useHermesActivity } from './data/use-hermes-activity';
import { atWork, useCodingSessions } from './agents/coding-feed';
import { CodingSessions } from './agents/coding-sessions';
import { gatewaySummary } from './data/activity-format';
import { ActivityLog } from './ui/activity-log';
import { VaultPanel } from './ui/vault-panel';
import { VaultBook } from './ui/vault-book';
import { CityDirectory, type PlaceSignal } from './ui/city-directory';
import { readView, writeView, type SavedView } from './data/saved-view';
import { CityMinimap } from './ui/city-minimap';
import { Breadcrumbs, type Crumb } from './ui/breadcrumbs';
import { CommandPalette, paletteShortcut, type Command } from './ui/command-palette';
import type { ChatState } from './ui/chat-panel';
import { recentActivityMs } from '../shared/hermes-activity';
import { useVaultNotes } from './data/use-vault-notes';
import { lightModeLabels, useDaylightClock, type LightMode } from './world/daylight';
import { AgentsBoard } from './office/agents-board';
import { WalkHud } from './office/walk-hud';
import { agentStatus } from './office/agent-state';
import { play, setAmbience, useSoundOn } from './sound/sound';
import type { Place } from './data/city';

const lightModes: LightMode[] = ['auto', 'day', 'dusk', 'night'];
// The 3D world (three.js and its effects) loads in its own chunk, after the interface is usable.
const City = lazy(() => import('./world/city').then(module => ({ default: module.City })));
// If that chunk cannot be downloaded (network, or a rebuild while the tab was open), only the scene fails.
class WorldBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? <div className="canvas-fallback" role="alert">No se pudo cargar la ciudad 3D. Recarga la página; el directorio y el chat siguen disponibles.</div> : this.props.children; }
}

/** The city, now the «Oficina 3D» of the shell: it stays mounted once visited (chats in progress and their
 * «Permitir» are never lost) and its scene stops drawing while another section is on screen. */
export function Office({ status, active, onWaiting, onWatson }: { status: Status | null; active: boolean; onWaiting?: (waiting: string | null) => void; onWatson?: () => void }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [firstPerson, setFirstPerson] = useState(false);
  const [connected, setConnected] = useState(false);
  const [catalog, setCatalog] = useState<HermesCatalog | null>(null);
  const [catalogError, setCatalogError] = useState('');
  useLoadLumaSettings();
  const [expandedId, setExpandedId] = useState<string | null>(null);
  // Leaving the place (or closing the panel) shrinks it again.
  useKeyedEffect(selected ?? '', () => setExpandedId(null));
  const lumaName = useLumaName();
  const places = useMemo(() => catalogPlaces(catalog, lumaName), [catalog, lumaName]);
  const selectablePlaces = useMemo(() => [...places, ...servicePlaces(catalog)], [places, catalog]);
  const [inside, setInside] = useState(false);
  const [integrationsInside, setIntegrationsInside] = useState(false);
  const [profileRoom, setProfileRoom] = useState<string | null>(null);
  const [profileTab, setProfileTab] = useState<ProfileTab>('info');
  const [libraryTab, setLibraryTab] = useState<'chat' | 'documents'>('chat');
  const [libraryKind, setLibraryKind] = useState<CatalogEntry['kind'] | null>(null);
  // Attachment waiting in each chat, keyed by 'library' (Luma) or profile id.
  const [attachments, setAttachments] = useState<Record<string, DocumentSource>>({});
  const [lightMode, setLightMode] = useState<LightMode>(() => readView().lightMode ?? 'auto');
  const [restored, setRestored] = useState(false);
  const daylight = useDaylightClock(lightMode);
  const hermesActivity = useHermesActivity(status?.csrf);
  const coding = useCodingSessions();  // the code workshop's agents, from their own records
  const [logOpen, setLogOpen] = useState(false);
  const [vaultRoom, setVaultRoom] = useState<string | null>(null);
  const [vaultFolder, setVaultFolder] = useState<string | null>(null);
  // The note opened as a book, with the vault it belongs to.
  const [book, setBook] = useState<{ vault: string; note: string; edit?: boolean } | null>(null);
  // Chats with a turn in progress stay mounted even when their panel closes, so a pending «Permitir» is never lost.
  const [chats, setChats] = useState<Record<string, ChatState>>({});
  const reportChat = useCallback((id: string, state: ChatState) => setChats(previous => {
    const before = previous[id];
    if (before?.busy === state.busy && before?.approvals === state.approvals) return previous;
    // Sound cues follow the real chat: sent, answered, and an agent asking for permission.
    if (state.approvals > (before?.approvals ?? 0)) play('approval');
    else if (state.busy && !before?.busy) play('send');
    else if (!state.busy && before?.busy) play('receive');
    return { ...previous, [id]: state };
  }), []);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [walkHint, setWalkHint] = useState('Entrar al recorrido · flechas o WASD / ratón · Esc para salir');
  useEffect(() => {
    if (!status?.csrf) return;
    let live = true;
    const refresh = () => getHermesCatalog().then(data => { if (live) { setCatalog(data); setCatalogError(''); } })
      .catch(() => { if (live) setCatalogError('No se pudo actualizar Hermes. Los datos anteriores pueden estar desactualizados.'); });
    void refresh();
    const timer = setInterval(() => { if (!window.document.hidden) void refresh(); }, 30000);
    return () => { live = false; clearInterval(timer); };
  }, [status?.csrf]);
  useEffect(() => { if (selected && !selectablePlaces.some(place => place.id === selected)) setSelected(null); }, [selectablePlaces, selected]);
  const place = selectablePlaces.find(p => p.id === selected);
  const vault = useVaultNotes(vaultRoom ?? (place?.kind === 'vault' ? place.id : null) ?? book?.vault ?? null);
  const enterVault = (id: string) => { setInside(false); setIntegrationsInside(false); setProfileRoom(null); setVaultRoom(id); setFirstPerson(true); setSelected(null); };
  const openBook = (vaultId: string, note: string, edit = false) => { setBook({ vault: vaultId, note, edit }); setLogOpen(false); };
  const closeBook = useCallback(() => setBook(null), []);
  const turnPage = useCallback((note: string) => setBook(previous => previous && { ...previous, note }), []);
  const openShelf = (folder: string | null) => { if (vaultRoom) { setVaultFolder(folder); setSelected(vaultRoom); setLogOpen(false); } };
  // A note or document goes to the chosen chat (Luma or a profile); it is sent only with the user's next message there.
  const consultTargets = useMemo(() => consultTargetsFor(lumaName, catalog?.profiles ?? []), [catalog, lumaName]);
  const attach = (target: string, source?: DocumentSource) => setAttachments(previous => { const next = { ...previous }; if (source) next[target] = source; else delete next[target]; return next; });
  // A renamed or deleted library copy updates or leaves every chat it was attached to.
  const changeAttachment = (id: string, source?: DocumentSource) => setAttachments(previous => Object.fromEntries(Object.entries(previous).flatMap(([target, item]) => item.id !== id ? [[target, item]] : source ? [[target, source]] : [])));
  // A profile that leaves the catalogue drops its pending attachment, so it never comes back unasked.
  useEffect(() => setAttachments(previous => {
    const kept = Object.entries(previous).filter(([target]) => consultTargets.some(item => item.id === target));
    return kept.length === Object.keys(previous).length ? previous : Object.fromEntries(kept);
  }), [consultTargets]);
  const consult = (source: DocumentSource, target: string) => {
    attach(target, source); setSelected(target); setVaultFolder(null); setBook(null); setLogOpen(false);
    if (target === 'library') setLibraryTab('chat'); else setProfileTab('chat');
  };
  const enterIntegrations = () => { setVaultRoom(null); setInside(false); setProfileRoom(null); setIntegrationsInside(true); setFirstPerson(true); setSelected(null); };
  const enterProfile = (id: string) => { setVaultRoom(null); setInside(false); setIntegrationsInside(false); setProfileRoom(id); setFirstPerson(true); setSelected(null); };
  const select = (id: string) => {
    if (id.startsWith('service-')) { setVaultRoom(null); setInside(false); setProfileRoom(null); setIntegrationsInside(true); setFirstPerson(true); }
    if (id !== selected) setVaultFolder(null);
    if (id !== selected) setProfileTab('info');
    setSelected(id); setLibraryTab('chat'); setLogOpen(false);
  };
  const openChat = (id: string) => {
    if (id !== selected) setVaultFolder(null);
    setSelected(id); setLogOpen(false);
    if (id === 'library') setLibraryTab('chat'); else setProfileTab('chat');
  };
  const browse = (kind?: CatalogEntry['kind']) => { setSelected('library'); setLibraryTab('documents'); setLibraryKind(kind ?? null); };
  // A card in «Agentes» asked to see this agent here or to talk to it: done once per request, while rendering
  // (no effect needed: the request number tells whether it was already handled).
  const focus = useOfficeFocus();
  const handledFocus = useRef(0);
  if (focus && focus.n !== handledFocus.current && (Date.now() - focus.at > FOCUS_FOR || places.some(place => place.id === focus.id))) {
    handledFocus.current = focus.n;
    if (Date.now() - focus.at <= FOCUS_FOR) {
      // «Verlo en la ciudad»: out of any room or first person first, so the city is what you see.
      if (focus.mode === 'select') { setVaultRoom(null); setInside(false); setIntegrationsInside(false); setProfileRoom(null); setFirstPerson(false); }
      if (focus.mode === 'chat') openChat(focus.id); else select(focus.id);
    }
  }
  const exit = () => { setBook(null); setVaultRoom(null); setVaultFolder(null); setInside(false); setIntegrationsInside(false); setProfileRoom(null); setFirstPerson(false); setSelected(null); };
  // The profile's own space: same look, theme and real declarations as in the city.
  const room = useMemo<ProfileRoom | undefined>(() => {
    const profile = catalog?.profiles.find(item => item.id === profileRoom);
    const building = places.find(item => item.id === profileRoom);
    if (!profile || !building) return undefined;
    const services = serviceGroups(catalog).flatMap(service => service.bindings.filter(binding => binding.profile.id === profile.id).map(binding => ({ id: service.id, name: service.name, enabled: binding.server.enabled })));
    return { profile, style: building.buildingStyle || 'archive', seed: building.position[0] + building.position[2], services };
  }, [catalog, places, profileRoom]);
  useEffect(() => { if (profileRoom && catalog && !room) setProfileRoom(null); }, [profileRoom, catalog, room]);
  const station = (kind: RoomStation) => { if (room) { setSelected(room.profile.id); setProfileTab(kind === 'chat' ? 'chat' : kind === 'skills' ? 'skills' : 'info'); } };
  // The book shows once its vault's listing is loaded; navigation is blocked exactly while it shows.
  const bookOpen = !!book && vault.listing?.vault.id === book.vault;
  const vaultName = catalog?.vaults?.find(item => item.id === vaultRoom)?.name ?? '';
  const kind = vaultRoom ? 'vault' : integrationsInside ? 'integrations' : room ? 'profile' : inside ? 'library' : 'city';
  const copy = sceneCopy(kind, firstPerson, vaultRoom ? vaultName : room?.profile.label);
  const indoors = kind !== 'city';
  // The last view comes back once the catalogue says which profiles, vaults and places still exist.
  useEffect(() => {
    if (restored || !catalog) return;
    const saved = readView(), exists = (id?: string | null) => !!id && [...catalogPlaces(catalog), ...servicePlaces(catalog)].some(item => item.id === id);
    const interior = saved.interior;
    if (interior?.kind === 'library') { setInside(true); setFirstPerson(true); }
    else if (interior?.kind === 'integrations') enterIntegrations();
    else if (interior?.kind === 'profile' && exists(interior.id)) enterProfile(interior.id);
    else if (interior?.kind === 'vault' && exists(interior.id)) enterVault(interior.id);
    else if (saved.firstPerson) setFirstPerson(true);
    if (exists(saved.selected)) setSelected(saved.selected!);
    if (saved.profileTab) setProfileTab(saved.profileTab);
    if (saved.libraryTab) setLibraryTab(saved.libraryTab);
    setRestored(true);
  }, [catalog, restored]); // runs once per load; the enter* helpers only set state
  useEffect(() => {
    if (!restored) return;
    const interior: SavedView['interior'] = vaultRoom ? { kind: 'vault', id: vaultRoom } : profileRoom ? { kind: 'profile', id: profileRoom }
      : integrationsInside ? { kind: 'integrations' } : inside ? { kind: 'library' } : null;
    writeView({ lightMode, firstPerson, selected, profileTab, libraryTab, interior });
  }, [restored, lightMode, firstPerson, selected, profileTab, libraryTab, vaultRoom, profileRoom, integrationsInside, inside]);
  // What each agent is really doing, for its card and its bubble in the city.
  const statuses = useMemo(() => Object.fromEntries((catalog?.profiles ?? []).map(profile =>
    [profile.id, agentStatus(hermesActivity.activity?.profiles[profile.id], chats[profile.id])])), [catalog, hermesActivity.activity, chats]);
  const actNear = useCallback((near: Place) => {
    if (near.kind === 'profile' || near.id === 'library') openChat(near.id); else select(near.id);
  }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps -- openChat/select only set state
  const soundOn = useSoundOn();
  // Wind with birds by day or crickets by night, only while walking the city on screen (and not when the
  // system asks to reduce motion).
  useEffect(() => {
    const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    setAmbience(active && firstPerson && kind === 'city' && soundOn && !calm ? (daylight.night > 0.5 ? 'night' : 'day') : null);
  }, [active, firstPerson, kind, soundOn, daylight.night > 0.5]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => setAmbience(null), []);
  const panelPlaces = selectablePlaces.filter(item => item.id === selected || chats[item.id]?.busy);
  const signals = useMemo(() => {
    const result: Record<string, PlaceSignal> = {};
    const now = Date.now();
    for (const item of places) {
      const last = hermesActivity.activity?.profiles[item.id]?.lastActivityAt;
      if (chats[item.id]?.approvals) result[item.id] = 'approval';
      else if (chats[item.id]?.busy) result[item.id] = 'busy';
      else if (last && now - Date.parse(last) < recentActivityMs) result[item.id] = 'live';
    }
    return result;
  }, [places, chats, hermesActivity.activity]);
  // The first chat waiting for «Permitir» while its conversation is not on screen.
  const waitingId = Object.keys(chats).find(id => chats[id].approvals && !(active && id === selected && (id === 'library' ? libraryTab : profileTab) === 'chat'));
  const waitingPlace = selectablePlaces.find(item => item.id === waitingId);
  // Another section is on screen: the rail tells who is waiting for «Permitir».
  const waitingName = waitingPlace ? catalog?.profiles.find(profile => profile.id === waitingPlace.id)?.label ?? lumaName : null;
  useEffect(() => { onWaiting?.(waitingName); }, [waitingName, onWaiting]);
  const closePanel = () => { setSelected(null); setLogOpen(false); };
  const interiorLabel = kind === 'vault' ? `Vault ${vaultName}` : kind === 'profile' ? `Espacio de ${room?.profile.label}` : kind === 'library' ? 'Biblioteca'
    : kind === 'integrations' ? 'Centro de integraciones' : firstPerson ? 'Paseo' : null;
  const placeLabel = place && (catalog?.profiles.find(profile => profile.id === place.id)?.label ?? place.name);
  const tabLabel = place?.id === 'library' ? { chat: 'Conversación', documents: 'Documentos' }[libraryTab]
    : place?.kind === 'profile' ? { info: 'Ficha', chat: 'Conversación', skills: 'Skills' }[profileTab] : null;
  const crumbs: Crumb[] = [
    { label: 'Ciudad', onClick: exit },
    ...(interiorLabel ? [{ label: interiorLabel, onClick: closePanel }] : []),
    ...(logOpen && !place ? [{ label: 'Registro' }] : []),
    ...(place && placeLabel ? [{ label: placeLabel, onClick: () => place.id === 'library' ? setLibraryTab('chat') : setProfileTab('info') }] : []),
    ...(tabLabel ? [{ label: tabLabel }] : []),
  ];
  const commands: Command[] = [
    ...places.map(item => ({ id: `open:${item.id}`, label: `Abrir ${item.name}`, group: 'Ir a', run: () => select(item.id) })),
    ...(catalog?.profiles ?? []).flatMap(profile => [
      { id: `chat:${profile.id}`, label: `Conversar con ${profile.label}`, group: 'Perfil', keywords: 'chat hablar', run: () => openChat(profile.id) },
      { id: `skills:${profile.id}`, label: `Skills de ${profile.label}`, group: 'Perfil', run: () => { select(profile.id); setProfileTab('skills'); } },
      { id: `enter:${profile.id}`, label: `Entrar en el espacio de ${profile.label}`, group: 'Perfil', keywords: 'interior', run: () => enterProfile(profile.id) },
    ]),
    ...(catalog?.vaults ?? []).map(item => ({ id: `vault:${item.id}`, label: `Entrar en el vault ${item.name}`, group: 'Obsidian', keywords: 'notas', run: () => enterVault(item.id) })),
    { id: 'luma', label: `Conversar con ${lumaName}`, group: 'Biblioteca', keywords: 'chat', run: () => openChat('library') },
    { id: 'documents', label: 'Documentos de la biblioteca', group: 'Biblioteca', keywords: 'importar catalogo', run: () => browse() },
    { id: 'integrations', label: 'Entrar en el centro de integraciones', group: 'MCP', keywords: 'herramientas', run: enterIntegrations },
    { id: 'city', label: 'Vista ciudad', group: 'Vista', keywords: 'salir', run: exit },
    { id: 'walk', label: 'Primera persona', group: 'Vista', keywords: 'pasear caminar', run: () => setFirstPerson(true) },
    { id: 'log', label: 'Registro de actividad', group: 'Vista', keywords: 'historial', run: () => { setSelected(null); setLogOpen(true); } },
    ...lightModes.map(mode => ({ id: `light:${mode}`, label: `Luz: ${lightModeLabels[mode]}`, group: 'Vista', keywords: 'iluminacion hora', run: () => setLightMode(mode) })),
  ];
  // Esc steps back one level: the open panel, then the activity log, then out of an interior or the walk.
  // Fields, editors, menus and the book handle their own Esc first.
  useEffect(() => {
    const back = (event: KeyboardEvent) => {
      if (!active) return;
      if (event.key !== 'Escape' || event.defaultPrevented || window.document.querySelector('dialog[open]')) return;
      if (event.target instanceof HTMLElement && event.target.closest('input, textarea, [contenteditable="true"]')) return;
      if (escapeShrinksChat(expandedId, selected)) setExpandedId(null);
      else if (selected) setSelected(null); else if (logOpen) setLogOpen(false); else if (indoors || firstPerson) exit(); else return;
      event.preventDefault();
    };
    window.addEventListener('keydown', back);
    return () => window.removeEventListener('keydown', back);
  });
  return <main hidden={!active} className={indoors || daylight.night > 0.5 ? 'inside-world' : undefined}>
    <div className="world"><WorldBoundary><Suspense fallback={<div className="canvas-fallback" role="status">Cargando la ciudad…</div>}><City paused={!active} statuses={statuses} coding={atWork(coding)} places={places} selected={selected} onSelect={select} firstPerson={firstPerson} blocked={!!selected || bookOpen} inside={inside} integrations={integrationsInside} room={room} onStation={station} services={serviceGroups(catalog)} onBrowse={browse} onExit={exit} daylight={daylight} activity={hermesActivity.activity} vault={vaultRoom ? { name: vaultName, shelves: vault.shelves } : undefined} onShelf={openShelf} onBook={id => vaultRoom && openBook(vaultRoom, id)}/></Suspense></WorldBoundary></div>
    <header className="topbar" data-theme="light"><a className="brand" href="/">a<span>AGORA<span className="brand-light">ONE</span></span></a>{crumbs.length > 1 ? <Breadcrumbs crumbs={crumbs}/> : <span className="top-note">TU MUNDO, EN UN LUGAR</span>}<div className="local-status"><i/> LOCAL · {systemTag}</div></header>
    <section data-theme="light" className={`intro ${indoors || daylight.night > 0.5 ? 'interior-intro' : ''}`}><div className="eyebrow">{copy.eyebrow}</div><h1>{copy.title}</h1><p>{copy.text}</p></section>
    <nav className="view-switch" aria-label="Modo de cámara"><button className={!firstPerson ? 'active' : ''} aria-label="Vista ciudad" onClick={exit}><span aria-hidden="true">↗</span> <span className="view-label">Vista ciudad</span></button><button className={firstPerson ? 'active' : ''} aria-label="Primera persona" onClick={() => setFirstPerson(true)}><span aria-hidden="true">◎</span> <span className="view-label">Primera persona</span></button>
      <button aria-pressed={logOpen} aria-label="Registro" title="Registro de lo que Hermes ha hecho en las últimas 24 horas" onClick={() => { setSelected(null); setLogOpen(!logOpen); }}><span aria-hidden="true">◷</span> <span className="view-label">Registro</span></button>
      <button aria-label={`Luz: ${lightModeLabels[lightMode]}`} title="Iluminación de la ciudad: hora real de Madrid o fija" onClick={() => setLightMode(lightModes[(lightModes.indexOf(lightMode) + 1) % lightModes.length])}><span aria-hidden="true">☀</span> <span className="view-label">{lightModeLabels[lightMode]}</span></button>
      <button aria-label="Paleta de comandos" title="Paleta de comandos: ir a cualquier lugar o acción" aria-keyshortcuts="Meta+K Control+K" onClick={() => setPaletteOpen(true)}><span aria-hidden="true">⌕</span> <span className="view-label">{paletteShortcut}</span></button></nav>
    {firstPerson && !selected && <button id="walk-button" className="walk-button" onClick={() => {
      const canvas = window.document.querySelector('canvas');
      if (!canvas) return;
      canvas.focus();
      Promise.resolve(canvas.requestPointerLock()).catch(() => {
        setWalkHint('Ratón libre · flechas o WASD para caminar · arrastra para mirar');
        canvas.focus();
      });
    }}>{walkHint}</button>}
    {vaultRoom ? <nav className="interior-tools" aria-label="Acciones del vault"><button onClick={() => openShelf(null)}>Ver notas</button><button onClick={exit}>Salir del vault</button></nav> : room ? <nav className="interior-tools" aria-label={`Acciones del espacio de ${room.profile.label}`}><button onClick={() => station('identity')}>Ver ficha</button><button onClick={() => station('chat')}>Conversar con {room.profile.label}</button><button onClick={exit}>Salir del espacio</button></nav> : integrationsInside ? <nav className="interior-tools" aria-label="Acciones del centro de integraciones"><button onClick={() => select('mcp-center')}>Ver MCPs</button><button onClick={exit}>Salir del centro</button></nav> : inside ? <nav className="interior-tools" aria-label="Acciones de biblioteca"><button onClick={() => browse()}>Abrir catálogo</button><button onClick={() => select('library')}>Hablar con {lumaName}</button><button onClick={exit}>Salir de la biblioteca</button></nav> : <CityDirectory catalog={catalog} error={catalogError} places={places} selected={selected} onSelect={select} signals={signals} onOpenChat={openChat}/>}
    {kind === 'city' && <AgentsBoard catalog={catalog} statuses={statuses} onWatson={() => onWatson?.()} onChat={openChat}
      onTasks={id => { select(id); setProfileTab('info'); }} onEnter={enterProfile}/>}
    {firstPerson && kind === 'city' && !selected && <WalkHud places={selectablePlaces.filter(item => item.kind !== 'service')} onUse={actNear}/>}
    <div className="world-caption" data-theme="light"><span>{copy.caption}</span><small>{copy.hint}</small></div>
    {logOpen && !place && <ActivityLog activity={hermesActivity.activity} catalog={catalog} error={hermesActivity.error} onRetry={hermesActivity.reload} onSelect={select} onClose={() => setLogOpen(false)}/>}
    {panelPlaces.map(place => <ChatExpandContext.Provider key={place.id} value={{ expanded: expandedFor(expandedId, selected) === place.id, toggle: () => setExpandedId(previous => previous === place.id ? null : place.id) }}><aside hidden={place.id !== selected} className={`detail-panel${expandedFor(expandedId, selected) === place.id ? ' expanded' : ''}`} aria-label={`Espacio ${place.name}`}><button className="close" aria-label="Cerrar espacio" onClick={() => setSelected(null)}>×</button><div className="eyebrow">{place.kind === 'profile' ? 'PERFIL HERMES' : place.kind === 'space' ? 'ESPACIO HERMES' : place.kind === 'vault' ? 'OBSIDIAN · VAULT LOCAL' : place.kind === 'service' ? 'MCP · SERVICIO CONFIGURADO' : place.kind === 'workshop' ? 'AGENTES DE CÓDIGO · ESTE MAC' : 'BIBLIOTECA · AGORAONE'}</div><h2>{place.character || place.name}<span style={{ background: place.color }}/></h2><p className="description">{place.description}</p>
      {place.id === 'library' ? <LibraryPanel status={status} onConnected={() => setConnected(true)} inside={inside} onEnter={() => { setVaultRoom(null); setIntegrationsInside(false); setProfileRoom(null); setInside(true); setFirstPerson(true); setSelected(null); }} tab={libraryTab} onTab={setLibraryTab} kind={libraryKind} onKind={setLibraryKind} document={attachments.library} onDetach={() => attach('library')} targets={consultTargets} onConsult={consult} onChanged={changeAttachment} onChatState={state => reportChat('library', state)}/> : place.kind === 'workshop' ? <CodingSessions sessions={coding} discreet={false} now={Date.now()} compact/> : catalog && (place.id === 'mcp-center' ? <IntegrationsPanel catalog={catalog} inside={integrationsInside} onEnter={enterIntegrations} onSelect={select}/> : place.kind === 'vault' ? <VaultPanel key={place.id} vaultId={place.id} listing={vault.listing} error={vault.error} onRetry={vault.reload} inside={vaultRoom === place.id} onEnter={() => enterVault(place.id)} folder={vaultFolder} onFolder={setVaultFolder} onRead={id => openBook(place.id, id)} reading={book?.vault === place.id ? book.note : null} onCreated={id => { vault.reload(); openBook(place.id, id, true); }}/> : place.kind === 'service' ? <ResourcePanel key={place.id} id={place.id} catalog={catalog} onSelect={select} activity={hermesActivity.activity}/> : <HermesPanel key={place.id} id={place.id} catalog={catalog} onSelect={select} status={status} onConnected={() => setConnected(true)} tab={place.id === selected ? profileTab : 'chat'} onTab={setProfileTab} inside={profileRoom === place.id} onEnter={() => enterProfile(place.id)} activity={hermesActivity} document={attachments[place.id]} onDetach={() => attach(place.id)} onChatState={state => reportChat(place.id, state)}/>)}
    </aside></ChatExpandContext.Provider>)}
    {waitingPlace && <div className="approval-toast" role="alert"><span>{catalog?.profiles.find(profile => profile.id === waitingPlace.id)?.label ?? lumaName} espera tu permiso para usar una herramienta.</span><button onClick={() => openChat(waitingPlace.id)}>Ver conversación</button></div>}
    {firstPerson && kind === 'city' && <CityMinimap places={places} onSelect={select}/>}
    <CommandPalette commands={commands} open={paletteOpen} onOpen={setPaletteOpen} enabled={active}/>
    {bookOpen && book && vault.listing && <VaultBook vaultId={book.vault} vaultName={vault.listing.vault.name} noteId={book.note} notes={vault.listing.notes}
      onOpen={turnPage} onClose={closeBook} targets={consultTargets} onConsult={consult} onChanged={vault.reload} startEditing={book.edit}/>}
    <footer className="statusbar"><span>● {lumaFooter(connected, status, lumaName)}</span><span role="status" title="Dato real leído del estado del gateway de Hermes cada 15 s">◉ {hermesActivity.error ? 'Gateway Hermes · no se pudo leer su estado' : gatewaySummary(hermesActivity.activity)}</span><span>Paseos y peatones: ambiente, no tareas reales · sin llamadas a modelos</span></footer>
  </main>;
}

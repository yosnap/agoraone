import { request } from './client';

const core = <T>(path: string, body?: unknown, method?: string) => request<T>(`/core${path}`, body, method);

// Alertas críticas de Central (1.11): el núcleo las vigila y congela un encargo para un bot de Orca; solo se envía al pulsar
// «Aprobar y enviar». El texto de la alerta es dato, siempre se muestra como texto.
export type AlertBotKind = 'web' | 'ssl' | 'deps';
export type LaunchAgent = 'claude' | 'codex';
export const LAUNCH_AGENTS: Record<LaunchAgent, string> = { claude: 'Claude Code', codex: 'Codex' };
export type AlertsWatchSettings = { enabled: boolean; minutes: number; bots: Partial<Record<AlertBotKind, string>>; serverBot: string | null;
  skipQuiet: boolean; telegram: boolean; notifyResolved: boolean; launchAgent: LaunchAgent; available: { id: string; name: string }[]; problem: string | null };
export type AlertsWatchSettingsIn = Partial<{ enabled: boolean; minutes: number; bots: Partial<Record<AlertBotKind, string | null>>; serverBot: string | null; skipQuiet: boolean; telegram: boolean; notifyResolved: boolean; launchAgent: LaunchAgent }>;
export type WatchedAlert = { key: string; kind: string; name: string; /** What Central says about it (data, cleaned by the core). */ detail?: string; state: string; reason: string | null; since: string; fingerprint: string | null;
  screenOnly?: boolean;
  /** The daily cap of phone notices stopped it: it never reached the phone nor Telegram. */
  capped?: boolean;
  errand: { mode?: 'errand' | 'launch' | 'issue' | 'vscode'; agent?: LaunchAgent; bot?: string; project: string; repo: string; subject: string; body: string } | null };

export const getAlertsWatchSettings = () => core<AlertsWatchSettings>('/central/alerts-watch/settings');
export const saveAlertsWatchSettings = (changes: AlertsWatchSettingsIn) => core<AlertsWatchSettings>('/central/alerts-watch/settings', changes, 'PUT');
export const getWatchedAlerts = () => core<{ alerts: WatchedAlert[] }>('/central/alerts-watch');
/** The approval is bound to the errand the user saw: the core refuses it if the errand changed since (its fingerprint). */
export const approveAlert = (key: string, fingerprint: string) => core<AssignDone>(`/central/alerts-watch/${encodeURIComponent(key)}/approve`, { fingerprint });
/** The user's own pick for one alert (the settings stay as they are): the core freezes that errand and returns it to preview. */
export const assignAlert = (key: string, destination: string) => core<{ alert: WatchedAlert }>(`/central/alerts-watch/${encodeURIComponent(key)}/assign`, { destination });
export type AssignDone = { bot: string; state: string; mode?: string; message?: string; url?: string };
export const dismissAlert = (key: string) => core<{ dismissed: boolean }>(`/central/alerts-watch/${encodeURIComponent(key)}/dismiss`, {});

const KIND_LABELS: Record<string, string> = { web: 'Web caída', ssl: 'Certificado', deps: 'Dependencias', server: 'Servidor', patches: 'Parches' };
export const kindLabel = (alert: WatchedAlert) => KIND_LABELS[alert.kind] ?? 'Alerta';
/** The human summary of a card: type, project and repository, never the errand written for the agent. */
export const alertSummary = (alert: WatchedAlert) => [kindLabel(alert), alert.errand?.project === alert.name ? null : alert.errand?.project, alert.errand?.repo].filter(Boolean).join(' · ');
/** What to do about a notice: the core's reason already carries the concrete step; its closing full stop is never doubled. */
export const noticeAdvice = (alert: WatchedAlert) => (alert.reason ?? 'No hay destino para arreglarla.').replace(/\.+$/, '') + '.';
/** A card without an errand is only a notice: nothing can be sent for it. */
export const isNoticeOnly = (alert: WatchedAlert) => alert.errand === null;
const SETTLED: Record<string, string> = { sent: 'Ya se envió.', failed: 'El envío falló y no se reintenta.', unsure: 'No se sabe si llegó a enviarse.', sending: 'Se está enviando.' };
/** Only an alert still waiting can be approved; a settled one would answer 409. */
export const canApprove = (alert: WatchedAlert) => alert.errand !== null && !(alert.state in SETTLED);
/** Only an alert that has not been sent can be assigned (again). */
export const canAssign = (alert: WatchedAlert) => !(alert.state in SETTLED);
export const settledText = (alert: WatchedAlert) => alert.reason ?? SETTLED[alert.state] ?? '';
/** What the card says when the daily cap kept a critical alert off the phone, so it does not go unnoticed. */
export const cappedNote = (alert: WatchedAlert) => !alert.capped || alert.state in SETTLED ? ''
  : `No llegó al móvil: ya se había alcanzado el tope diario de avisos.${alert.errand ? ' Puedes aprobarla desde aquí.' : ''}`;
export const isLaunch = (alert: WatchedAlert) => alert.errand?.mode === 'launch';
export const isLocal = (alert: WatchedAlert) => alert.errand?.mode === 'issue' || alert.errand?.mode === 'vscode';

/** What «Asignar a…» offers: the bots of Orca, a new agent, and without Orca an issue or the project's folder in VS Code. */
export const assignOptions = (bots: { id: string; name: string }[]) => [
  ...bots.map(bot => ({ value: `bot:${bot.id}`, label: `Bot ${bot.name}` })),
  ...(Object.entries(LAUNCH_AGENTS) as [LaunchAgent, string][]).map(([id, name]) => ({ value: `agent:${id}`, label: `Agente nuevo: ${name}` })),
  { value: 'issue', label: 'Crear issue en GitHub' },
  { value: 'vscode', label: 'Abrir en VS Code' },
];
const agentName = (alert: WatchedAlert) => LAUNCH_AGENTS[alert.errand?.agent ?? 'claude'] ?? LAUNCH_AGENTS.claude;
export const approveLabel = (alert: WatchedAlert) => !alert.errand ? '' : alert.errand.mode === 'issue' ? 'Crear la issue' : alert.errand.mode === 'vscode' ? 'Abrir en VS Code y copiar el encargo' : isLaunch(alert) ? `Arreglar con ${agentName(alert)}` : `Aprobar y enviar a ${alert.errand.bot}`;
/** What the card says it will do with the exact errand shown above. */
export const approveNote = (alert: WatchedAlert) => !alert.errand ? '' : alert.errand.mode === 'issue'
  ? `Se creará una issue en ${alert.errand.repo} con tu \`gh\`, con este texto tal cual. No sale nada al móvil.`
  : alert.errand.mode === 'vscode' ? 'Se abrirá la carpeta del proyecto en VS Code y este texto irá al portapapeles. No se arranca ningún agente; al móvil solo llega el aviso.'
  : isLaunch(alert)
  ? `Se abrirá un espacio de trabajo nuevo en Orca y ${agentName(alert)} recibirá este encargo tal cual.`
  : `Se enviará tal cual al bot ${alert.errand.bot}, a un chat nuevo.`;
export const approvedNote = (alert: WatchedAlert) => alert.errand?.mode === 'issue' ? 'Issue creada.' : alert.errand?.mode === 'vscode' ? 'Abierto en VS Code.' : isLaunch(alert) ? `${agentName(alert)} lanzado en Orca.` : 'Encargo enviado al bot.';

// Telegram (1.11): el bot es del usuario; el token vive solo en el Llavero y nunca vuelve. El código de emparejado se ve una vez.
export type TelegramPairing = { paired: boolean; pairedAt: string | null; codePending: boolean };
export type TelegramCode = { code: string; expiresAt: string; minutes: number };
export const getTelegramPairing = () => core<TelegramPairing>('/telegram/pairing');
export const newTelegramCode = () => core<TelegramCode>('/telegram/pairing/code', {});
export const forgetTelegramPairing = () => core<TelegramPairing>('/telegram/pairing', undefined, 'DELETE');

// Carpeta local de cada repositorio de los proyectos (Ajustes › Alertas de Central) y visibilidad del repositorio de una issue.
export type RepoFolder = { repo: string; projects: string[]; path: string | null };
export type IssueVisibility = { repo: string; visibility: 'public' | 'private' | 'internal' | null };
export const getRepoFolders = () => core<{ repos: RepoFolder[] }>('/central/alerts-watch/repo-folders');
export const chooseRepoFolder = (repo: string) => core<{ repos: RepoFolder[]; chosen: boolean }>('/central/alerts-watch/repo-folders/choose', { repo });
export const removeRepoFolder = (repo: string) => core<{ repos: RepoFolder[] }>('/central/alerts-watch/repo-folders/remove', { repo });
export const getIssueVisibility = (key: string) => core<IssueVisibility>(`/central/alerts-watch/${encodeURIComponent(key)}/issue-visibility`);
/** What to say before «Crear la issue»: a public repository is shown to everyone; an unknown one could not be checked; private says nothing. */
export const visibilityWarning = (visibility: IssueVisibility['visibility'] | undefined) => visibility === 'public' ? 'Este repositorio es público: la issue la verá cualquiera.'
  : visibility === undefined || visibility === null ? 'No se ha podido comprobar si el repositorio es público: revisa el texto antes de crear la issue.' : '';

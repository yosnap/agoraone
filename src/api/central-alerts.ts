import { request } from './client';

const core = <T>(path: string, body?: unknown, method?: string) => request<T>(`/core${path}`, body, method);

// Alertas críticas de Central (1.11): el núcleo las vigila y congela un encargo para un bot de Orca; solo se envía al pulsar
// «Aprobar y enviar». El texto de la alerta es dato, siempre se muestra como texto.
export type AlertBotKind = 'web' | 'ssl' | 'deps';
export type LaunchAgent = 'claude' | 'codex';
export const LAUNCH_AGENTS: Record<LaunchAgent, string> = { claude: 'Claude Code', codex: 'Codex' };
export type AlertsWatchSettings = { enabled: boolean; minutes: number; bots: Partial<Record<AlertBotKind, string>>; serverBot: string | null;
  skipQuiet: boolean; telegram: boolean; launchAgent: LaunchAgent; available: { id: string; name: string }[]; problem: string | null };
export type AlertsWatchSettingsIn = Partial<{ enabled: boolean; minutes: number; bots: Partial<Record<AlertBotKind, string | null>>; serverBot: string | null; skipQuiet: boolean; telegram: boolean; launchAgent: LaunchAgent }>;
export type WatchedAlert = { key: string; kind: string; name: string; state: string; reason: string | null; since: string; fingerprint: string | null;
  errand: { mode?: 'errand' | 'launch'; agent?: LaunchAgent; bot?: string; project: string; repo: string; subject: string; body: string } | null };

export const getAlertsWatchSettings = () => core<AlertsWatchSettings>('/central/alerts-watch/settings');
export const saveAlertsWatchSettings = (changes: AlertsWatchSettingsIn) => core<AlertsWatchSettings>('/central/alerts-watch/settings', changes, 'PUT');
export const getWatchedAlerts = () => core<{ alerts: WatchedAlert[] }>('/central/alerts-watch');
/** The approval is bound to the errand the user saw: the core refuses it if the errand changed since (its fingerprint). */
export const approveAlert = (key: string, fingerprint: string) => core<{ bot: string; state: string; mode?: string }>(`/central/alerts-watch/${encodeURIComponent(key)}/approve`, { fingerprint });
export const dismissAlert = (key: string) => core<{ dismissed: boolean }>(`/central/alerts-watch/${encodeURIComponent(key)}/dismiss`, {});

/** A card without an errand is only a notice: nothing can be sent for it. */
export const isNoticeOnly = (alert: WatchedAlert) => alert.errand === null;
const SETTLED: Record<string, string> = { sent: 'Ya se envió.', failed: 'El envío falló y no se reintenta.', unsure: 'No se sabe si llegó a enviarse.', sending: 'Se está enviando.' };
/** Only an alert still waiting can be approved; a settled one would answer 409. */
export const canApprove = (alert: WatchedAlert) => alert.errand !== null && !(alert.state in SETTLED);
export const settledText = (alert: WatchedAlert) => alert.reason ?? SETTLED[alert.state] ?? '';
export const isLaunch = (alert: WatchedAlert) => alert.errand?.mode === 'launch';
const agentName = (alert: WatchedAlert) => LAUNCH_AGENTS[alert.errand?.agent ?? 'claude'] ?? LAUNCH_AGENTS.claude;
export const approveLabel = (alert: WatchedAlert) => !alert.errand ? '' : isLaunch(alert) ? `Arreglar con ${agentName(alert)}` : `Aprobar y enviar a ${alert.errand.bot}`;
/** What the card says it will do with the exact errand shown above. */
export const approveNote = (alert: WatchedAlert) => !alert.errand ? '' : isLaunch(alert)
  ? `Se abrirá un espacio de trabajo nuevo en Orca y ${agentName(alert)} recibirá este encargo tal cual.`
  : `Se enviará tal cual al bot ${alert.errand.bot}, a un chat nuevo.`;
export const approvedNote = (alert: WatchedAlert) => isLaunch(alert) ? `${agentName(alert)} lanzado en Orca.` : 'Encargo enviado al bot.';

// Telegram (1.11): el bot es del usuario; el token vive solo en el Llavero y nunca vuelve. El código de emparejado se ve una vez.
export type TelegramPairing = { paired: boolean; pairedAt: string | null; codePending: boolean };
export type TelegramCode = { code: string; expiresAt: string; minutes: number };
export const getTelegramPairing = () => core<TelegramPairing>('/telegram/pairing');
export const newTelegramCode = () => core<TelegramCode>('/telegram/pairing/code', {});
export const forgetTelegramPairing = () => core<TelegramPairing>('/telegram/pairing', undefined, 'DELETE');

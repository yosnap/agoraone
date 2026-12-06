import type { Status } from '../api/client';

/** What the footer says about Luma and her provider (it does not measure the other profiles or their Hermes). */
export function lumaFooter(connected: boolean, status: Status | null, name = 'Luma'): string {
  if (connected) return `${name} conectada · respuesta real recibida`;
  if (status?.state === 'configured') return `${name} configurada · respuesta por verificar`;
  if (status?.state === 'missing') return `${name}: no se encuentra Hermes`;
  return `${name}: falta configurar el proveedor`;
}

/** Warns before writing when the installed Hermes is not the commit AgoraOne was verified against. */
export function unverifiedHermesNotice(status: Status | null): string | null {
  const commit = status?.commit;
  if (!commit || commit.verified !== false) return null;
  const installed = commit.installed ? `, instalada ${commit.installed}${commit.dirty ? ' con cambios locales' : ''}` : '';
  return `Tu Hermes no es la versión verificada por AgoraOne (esperada ${commit.expected}${installed}). AgoraOne no puede conversar con esta instalación; consulta docs/arranque.md.`;
}

import { useSyncExternalStore } from 'react';
import { getLumaSettings, type LumaSettings } from '../api/client';
import { useMountEffect } from '../ui/use-mount-effect';

export const DEFAULT_LUMA_NAME = 'Luma';
/** What a Luma without saved choices uses; the server holds the same values. */
export const DEFAULT_LUMA_TONE = { register: 'elegante', humor: 'ligero', length: 'escueto' };
export const LUMA_NAME_MAX = 40;
export const LUMA_ABOUT_MAX = 2000;

let current: Pick<LumaSettings, 'name' | 'about'> = { name: DEFAULT_LUMA_NAME, about: '' };
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };

/** Stores what the server holds for Luma and tells every screen that shows her name. */
export function setLumaSettings(next: Pick<LumaSettings, 'name' | 'about'>) {
  const name = next.name.trim() || DEFAULT_LUMA_NAME;
  if (name === current.name && next.about === current.about) return;
  current = { name, about: next.about };
  listeners.forEach(listener => listener());
}

/** Luma's name as the user set it (the default when nothing is set or the server cannot be read). */
export function useLumaName(): string {
  const name = useSyncExternalStore(subscribe, () => current.name);
  return name;
}

/** The first screen that needs the name asks the server once; a failed read keeps the default. */
let asked = false;
let loaded = false;
function loadLumaSettings() {
  if (asked || loaded) return;
  asked = true;
  getLumaSettings().then(next => { loaded = true; setLumaSettings(next); }).catch(() => { asked = false; });
}
/** A failed read is tried again each time the window regains focus, until one succeeds. */
export function useLoadLumaSettings() {
  useMountEffect(() => {
    loadLumaSettings();
    window.addEventListener('focus', loadLumaSettings);
    return () => window.removeEventListener('focus', loadLumaSettings);
  });
}

/** Same limits as the server, so an over-long value is refused before it is sent. */
export function lumaFormProblem(name: string, about: string): string | null {
  if (Array.from(name.trim()).length > LUMA_NAME_MAX) return `El nombre admite como máximo ${LUMA_NAME_MAX} caracteres.`;
  if (Array.from(about.trim()).length > LUMA_ABOUT_MAX) return `«Sobre ella» admite como máximo ${LUMA_ABOUT_MAX} caracteres.`;
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(name)) return 'El nombre no puede llevar saltos de línea ni caracteres de control.';
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u2028\u2029]/.test(about.replace(/\r\n/g, '\n'))) return '«Sobre ella» no admite caracteres de control salvo el salto de línea.';
  return null;
}

type Target = { id: string; label: string; color?: string };
/** «Consultar con» targets: Luma first, told apart from a profile that happens to carry the same name. */
export function consultTargetsFor(lumaName: string, profiles: { id: string; label: string; color?: string }[]): Target[] {
  const clash = profiles.some(profile => profile.label.trim().toLowerCase() === lumaName.trim().toLowerCase());
  return [{ id: 'library', label: clash ? `${lumaName} · biblioteca` : lumaName }, ...profiles.map(profile => ({ id: profile.id, label: profile.label, color: profile.color }))];
}

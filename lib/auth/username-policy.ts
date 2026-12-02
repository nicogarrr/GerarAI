/**
 * Política del nombre de usuario público (fase 3: comunidad con nombre
 * elegido por el usuario en vez de seudónimo por empresa).
 *
 * Misma regla en el alta, en el perfil y en el plugin de better-auth: un solo
 * módulo para que no diverjan. El nombre enlaza los comentarios del usuario
 * entre empresas (eso es visible en el formulario); nunca se sugiere el
 * nombre real.
 *
 * Reservados y ofensivos: lista corta y exacta (sin subcadenas, para no
 * cargarnos nombres legitimos tipo «analyst»). Es la primera linea, no un
 * filtro completo: la moderación sigue siendo la de reportes.
 */

export const USERNAME_MIN = 3;
export const USERNAME_MAX = 20;

/** Un cambio de nombre cada 30 días (fase 3): el nombre enlaza comentarios
 * entre empresas; cambiarlo a diario rompería los «seguidos» y la lectura de
 * la comunidad. Lo aplica la acción de servidor (lib/actions/username.actions). */
export const USERNAME_CHANGE_COOLDOWN_MS = 30 * 24 * 60 * 60 * 1000;

/** Código del rechazo duro por cooldown (hook del plugin); lo mapea
 * lib/auth/endpoint.ts a la copia i18n del ajuste. */
export const USERNAME_CHANGE_COOLDOWN_CODE = 'USERNAME_CHANGE_COOLDOWN';

/** Código de la respuesta «falta nombre de usuario» de las acciones de
 * comunidad (fase 3): comentar exige nombre público y el cliente abre el
 * flujo guiado en vez de mostrar un error. El voto no lo exige. */
export const USERNAME_REQUIRED_CODE = 'USERNAME_REQUIRED';

const USERNAME_RE = /^[a-z0-9_]+$/;
const EMAIL_LIKE_RE = /^\S+@\S+$/;

const RESERVED = new Set([
  'admin', 'administrador', 'administrator', 'soporte', 'support', 'ayuda', 'help',
  'gerarai', 'root', 'system', 'sistema', 'moderador', 'moderator', 'mod',
  'oficial', 'official', 'equipo', 'team', 'staff', 'null', 'undefined',
]);

const OFFENSIVE = new Set([
  'mierda', 'cabron', 'puta', 'puto', 'imbecil', 'subnormal', 'gilipollas',
  'fuck', 'shit', 'asshole', 'nazi', 'hitler', 'retard',
]);

export type UsernameInvalid = 'length' | 'chars' | 'email' | 'reserved' | 'offensive';

/** El nombre se guarda y compara normalizado (minúsculas): «Pepe» y «pepe» son el mismo. */
export function normalizeUsername(value: string): string {
  return value.trim().toLowerCase();
}

export function validateUsername(raw: string): { ok: true; username: string } | { ok: false; reason: UsernameInvalid } {
  const username = normalizeUsername(raw);
  if (EMAIL_LIKE_RE.test(username)) return { ok: false, reason: 'email' };
  if (username.length < USERNAME_MIN || username.length > USERNAME_MAX) return { ok: false, reason: 'length' };
  if (!USERNAME_RE.test(username)) return { ok: false, reason: 'chars' };
  if (RESERVED.has(username)) return { ok: false, reason: 'reserved' };
  if (OFFENSIVE.has(username)) return { ok: false, reason: 'offensive' };
  return { ok: true, username };
}

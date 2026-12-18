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

/** Sin cooldown: el username se elige al crear la cuenta y se puede cambiar
 * en Ajustes cuando se quiera, siempre que el nuevo nombre esté libre (la
 * unicidad la cierra el índice único de Mongo). Es la única identidad
 * pública: el foro no tiene un alias aparte. */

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
  // Ruta del perfil inversor (/api/community/profiles/following): ese
  // nombre haría inalcanzable el perfil de quien lo eligiera.
  'following',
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

/**
 * Prefijo del seed demo de Comunidad (demo_lucia, demo_marco…): sus
 * perfiles y tesis se ven etiquetados Demo y fuera de los conteos
 * públicos. Una cuenta real que reclamara demo_* saldría marcada como
 * demo y excluida de esos conteos, así que el prefijo queda reservado
 * al reclamar nombre. `validateUsername` sigue aceptándolo: es la
 * comprobación de formato al buscar/ver un perfil demo existente.
 */
export const DEMO_USERNAME_PREFIX = 'demo_';

/** Prefijo de las cuentas de prueba E2E: su contenido se oculta de
 * Comunidad igual que el seed demo, así que tampoco se puede reclamar
 * como nombre real (quien lo eligiera saldría oculto sin saberlo). */
export const E2E_USERNAME_PREFIX = 'e2e_';

export function validateUsernameForClaim(raw: string): { ok: true; username: string } | { ok: false; reason: UsernameInvalid } {
  const checked = validateUsername(raw);
  if (!checked.ok) return checked;
  if (checked.username.startsWith(DEMO_USERNAME_PREFIX)) return { ok: false, reason: 'reserved' };
  if (checked.username.startsWith(E2E_USERNAME_PREFIX)) return { ok: false, reason: 'reserved' };
  // Mismo contrato por segmentos que la visibilidad de Comunidad:
  // «prueba_e2e_gerarai» se oculta como cuenta de prueba, así que una
  // persona real tampoco puede reclamarlo y salir oculta sin saberlo.
  const segments = checked.username.split(/[_-]+/).filter(Boolean);
  if (segments.some((seg) => seg === 'demo' || seg === 'e2e')
    || segments[0] === 'prueba' || segments[0] === 'test'
    || segments[0] === 'testing') return { ok: false, reason: 'reserved' };
  return checked;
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

/**
 * Nivel de detalle de la interfaz: «Simple», «Intermedio» o «Experto».
 *
 * Valores guardados (cuenta y cookie): `principiante` (= Simple),
 * `intermedio` y `avanzado` (= Experto). Se conservan los valores
 * históricos para no perder la elección de quien ya la tenía guardada;
 * al leer se aceptan también los alias visibles `simple` y `experto`.
 *
 * Persistencia: la elección se guarda en la cuenta (campo
 * `experienceMode` del documento de usuario, como el horizonte) y se
 * refleja en la cookie `gerarai_experience_mode` de este navegador. Al
 * pintar manda la cuenta; la cookie es el respaldo de este navegador.
 * Sin elección en ninguno de los dos sitios el modo efectivo es
 * «principiante» (Simple): es el nivel que se ve marcado en Perfil y
 * el que pinta Inicio y la ficha, sin jerga de entrada. «Primeros
 * pasos» sigue ofreciendo elegir antes de seguir (hasExperienceModeChoice
 * distingue «sin elección» del nivel efectivo).
 *
 * Qué cambia el nivel — y qué no:
 * - Simple (principiante): resumen en lenguaje llano y siguiente paso
 *   visibles sin tocar nada; el detalle técnico queda plegado tras un
 *   toque grande.
 * - Intermedio: densidad media, resumen breve sin explicaciones
 *   básicas repetidas; el detalle técnico sigue a un toque, en la
 *   misma pantalla.
 * - Experto (avanzado): el detalle técnico se ve de entrada y no se
 *   repiten las explicaciones básicas.
 * - Ningún módulo, dato ni cifra se oculta ni cambia en ningún nivel:
 *   las cifras son las mismas; solo cambia cuánto contexto las
 *   acompaña y si el detalle viene abierto o plegado.
 */
export const EXPERIENCE_MODE_COOKIE = 'gerarai_experience_mode';

export type ExperienceMode = 'principiante' | 'intermedio' | 'avanzado';

export const EXPERIENCE_MODES: readonly ExperienceMode[] = ['principiante', 'intermedio', 'avanzado'];

export const DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'principiante';

export function isExperienceMode(value: unknown): value is ExperienceMode {
  return value === 'principiante' || value === 'intermedio' || value === 'avanzado';
}

/** Densidad progresiva: 0 Simple, 1 Intermedio, 2 Experto. */
export function experienceRank(mode: ExperienceMode): 0 | 1 | 2 {
  return mode === 'principiante' ? 0 : mode === 'intermedio' ? 1 : 2;
}

/**
 * Elección guardada (cuenta o cookie) -> modo, o null si no hay elección
 * válida. Null es información: significa «todavía no ha elegido» y es lo
 * que hace que el onboarding ofrezca la elección en el primer uso.
 * Acepta los alias visibles: `simple` = principiante, `experto` = avanzado.
 */
export function parseExperienceModeChoice(value: unknown): ExperienceMode | null {
  if (value === 'simple') return 'principiante';
  if (value === 'experto') return 'avanzado';
  return isExperienceMode(value) ? value : null;
}

/** Valor guardado (o cualquier entrada) -> modo válido, fail-safe. */
export function parseExperienceMode(value: string | null | undefined): ExperienceMode {
  return parseExperienceModeChoice(value) ?? DEFAULT_EXPERIENCE_MODE;
}

/**
 * Modo efectivo al pintar: manda la elección de la cuenta (sigue al
 * usuario entre dispositivos); si la cuenta no tiene elección, la de la
 * cookie de este navegador; si ninguna, Simple (el defecto marcado).
 */
export function resolveExperienceMode(
  account: unknown,
  cookie: string | null | undefined,
): ExperienceMode {
  return parseExperienceModeChoice(account)
    ?? parseExperienceModeChoice(cookie)
    ?? DEFAULT_EXPERIENCE_MODE;
}

/** ¿Ya eligió nivel en la cuenta o en este navegador? */
export function hasExperienceModeChoice(
  account: unknown,
  cookie: string | null | undefined,
): boolean {
  return parseExperienceModeChoice(account) !== null
    || parseExperienceModeChoice(cookie) !== null;
}

/**
 * Modo de experiencia de la interfaz: «principiante», «intermedio» o «avanzado» (experto).
 *
 * Compartido por el layout servidor (lee la cookie y pinta el modo en el
 * primer render, sin parpadeo) y por el selector de Ajustes (escribe la
 * cookie y pide re-render, como el idioma y la barra lateral).
 *
 * Qué cambia el modo — y qué no:
 * - Principiante: resumen en lenguaje llano y siguiente paso visibles
 *   sin tocar nada; el detalle técnico queda plegado tras un toque grande.
 * - Intermedio: resumen llano breve, detalle plegado tras un toque.
 * - Avanzado (experto): el detalle técnico se ve de entrada y no se
 *   repiten las explicaciones básicas.
 * - Ningún módulo, dato ni cifra se oculta en ninguno de los dos modos:
 *   solo cambia cuánto contexto acompaña a cada dato.
 *
 * Sin cookie el modo es «avanzado»: es el comportamiento que la app ha
 * tenido siempre, así que nadie pierde detalle por no haber elegido.
 */
export const EXPERIENCE_MODE_COOKIE = 'gerarai_experience_mode';

export type ExperienceMode = 'principiante' | 'intermedio' | 'avanzado';

export const EXPERIENCE_MODES: readonly ExperienceMode[] = ['principiante', 'intermedio', 'avanzado'];

export const DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'avanzado';

export function isExperienceMode(value: unknown): value is ExperienceMode {
  return value === 'principiante' || value === 'intermedio' || value === 'avanzado';
}

/** Densidad progresiva: 0 principiante, 1 intermedio, 2 experto. */
export function experienceRank(mode: ExperienceMode): 0 | 1 | 2 {
  return mode === 'principiante' ? 0 : mode === 'intermedio' ? 1 : 2;
}

/** Valor de cookie (o cualquier entrada) -> modo válido, fail-safe. */
export function parseExperienceMode(value: string | null | undefined): ExperienceMode {
  // «experto» es el nombre visible del modo avanzado: se acepta como alias
  // para no perder el modo si la cookie llega con ese valor.
  if (value === 'experto') return 'avanzado';
  return isExperienceMode(value) ? value : DEFAULT_EXPERIENCE_MODE;
}

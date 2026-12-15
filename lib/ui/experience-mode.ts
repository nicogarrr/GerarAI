/**
 * Modo de experiencia de la interfaz: «principiante», «intermedio» o «experto».
 *
 * Compartido por el layout servidor (lee la cookie y pinta el modo en el
 * primer render, sin parpadeo) y por el selector de Ajustes (escribe la
 * cookie y pide re-render, como el idioma y la barra lateral).
 *
 * Qué cambia el modo — y qué no:
 * - Principiante: resumen llano y siguiente paso visibles sin tocar
 *   nada; el detalle técnico queda plegado tras un toque.
 * - Intermedio: densidad media, explicación breve y detalle a un toque.
 * - Experto: el detalle técnico se ve de entrada y no se repiten las
 *   explicaciones básicas.
 * - Ningún módulo, dato ni cifra se oculta en ningún modo:
 *   solo cambia cuánto contexto acompaña a cada dato.
 *
 * Sin cookie el modo es «intermedio» (densidad media, pensado también
 * para quien usa poco el móvil: objetivos táctiles grandes y detalle a
 * un toque, nunca scroll horizontal). La cookie histórica «avanzado»
 * se lee como «experto», sin perder el detalle que ya tenía.
 */
export const EXPERIENCE_MODE_COOKIE = 'gerarai_experience_mode';

export type ExperienceMode = 'principiante' | 'intermedio' | 'experto';

export const EXPERIENCE_MODES: readonly ExperienceMode[] = ['principiante', 'intermedio', 'experto'];

export const DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'intermedio';

export function isExperienceMode(value: unknown): value is ExperienceMode {
  return value === 'principiante' || value === 'intermedio' || value === 'experto';
}

/** Valor de cookie (o cualquier entrada) -> modo válido, fail-safe. */
export function parseExperienceMode(value: string | null | undefined): ExperienceMode {
  if (value === 'avanzado') return 'experto';
  return isExperienceMode(value) ? value : DEFAULT_EXPERIENCE_MODE;
}

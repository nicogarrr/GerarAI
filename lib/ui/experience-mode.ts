/**
 * Modo de experiencia de la interfaz: «principiante» o «avanzado».
 *
 * Compartido por el layout servidor (lee la cookie y pinta el modo en el
 * primer render, sin parpadeo) y por el selector de Ajustes (escribe la
 * cookie y pide re-render, como el idioma y la barra lateral).
 *
 * Qué cambia el modo — y qué no:
 * - Principiante: las explicaciones en lenguaje llano se ven sin tocar
 *   nada y el detalle técnico queda plegado tras un toque.
 * - Avanzado: el detalle técnico se ve de entrada y no se repiten las
 *   explicaciones básicas.
 * - Ningún módulo, dato ni cifra se oculta en ninguno de los dos modos:
 *   solo cambia cuánto contexto acompaña a cada dato.
 *
 * Sin cookie el modo es «avanzado»: es el comportamiento que la app ha
 * tenido siempre, así que nadie pierde detalle por no haber elegido.
 */
export const EXPERIENCE_MODE_COOKIE = 'gerarai_experience_mode';

export type ExperienceMode = 'principiante' | 'avanzado';

export const EXPERIENCE_MODES: readonly ExperienceMode[] = ['principiante', 'avanzado'];

export const DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'avanzado';

export function isExperienceMode(value: unknown): value is ExperienceMode {
  return value === 'principiante' || value === 'avanzado';
}

/** Valor de cookie (o cualquier entrada) -> modo válido, fail-safe. */
export function parseExperienceMode(value: string | null | undefined): ExperienceMode {
  return isExperienceMode(value) ? value : DEFAULT_EXPERIENCE_MODE;
}

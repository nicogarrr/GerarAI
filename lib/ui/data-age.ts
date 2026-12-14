/**
 * Antigüedad y procedencia de un dato, en lógica pura y testeable.
 *
 * La UI pinta tres cosas juntas y nunca por separado: de dónde sale el
 * dato (procedencia), de cuándo es (antigüedad) y si esa antigüedad ya
 * es demasiada para el uso que se le da (umbral declarado por quien
 * pinta, porque un precio de hace un día y una tesis de hace un día no
 * envejecen igual).
 *
 * Reglas honestas:
 * - Sin fecha válida no hay antigüedad inventada: estado «unknown» y la
 *   UI dice que la fecha no consta.
 * - Una fecha futura no es «recién actualizado»: se declara como futura
 *   (reloj o fuente desajustados) y no cuenta como fresca.
 * - La procedencia desconocida no se disfraza de oficial: solo es
 *   «official» lo que llega marcado como tal.
 */

export type DataProvenance = 'official' | 'inferred' | 'no-data' | 'unknown';

/** Normaliza las etiquetas que ya usa el motor (OFICIAL/INFERIDO/SIN_DATOS). */
export function parseProvenance(value: string | null | undefined): DataProvenance {
  switch ((value ?? '').trim().toUpperCase()) {
    case 'OFICIAL':
    case 'OFFICIAL':
      return 'official';
    case 'INFERIDO':
    case 'INFERRED':
    case 'DERIVADO':
    case 'ESTIMACION':
    case 'ESTIMACIÓN':
      return 'inferred';
    case 'SIN_DATOS':
    case 'SIN DATOS':
    case 'NO_DATA':
    case 'NO-DATA':
      return 'no-data';
    default:
      return 'unknown';
  }
}

export type DataAge =
  | { state: 'unknown' }
  | { state: 'future'; ageMs: number }
  | { state: 'fresh' | 'stale'; ageMs: number };

export const DEFAULT_STALE_AFTER_MS = 24 * 60 * 60 * 1000;

/**
 * Clasifica la antigüedad de `asOf` respecto a `now`.
 * `staleAfterMs` es el umbral de quien pinta: a partir de ahí (inclusive)
 * el dato se declara viejo, no se esconde ni se rejuvenece.
 */
export function classifyDataAge(
  asOf: string | Date | null | undefined,
  now: Date = new Date(),
  staleAfterMs: number = DEFAULT_STALE_AFTER_MS,
): DataAge {
  if (asOf === null || asOf === undefined || asOf === '') return { state: 'unknown' };
  const then = asOf instanceof Date ? asOf.getTime() : Date.parse(asOf);
  if (!Number.isFinite(then)) return { state: 'unknown' };
  const ageMs = now.getTime() - then;
  if (ageMs < 0) return { state: 'future', ageMs };
  // Infinity = «esta antigüedad nunca caduca por sí sola» (p. ej. un
  // documento histórico): se muestra la edad, sin declarar dato viejo.
  const threshold = staleAfterMs > 0 ? staleAfterMs : DEFAULT_STALE_AFTER_MS;
  return { state: ageMs >= threshold ? 'stale' : 'fresh', ageMs };
}

export type AgeUnit = 'minute' | 'hour' | 'day' | 'month' | 'year';

/**
 * Antigüedad en la unidad mayor que la expresa sin decimales («hace 3
 * días», no «hace 72 horas»). Menos de un minuto es «ahora mismo»
 * (value 0, unit minute). Meses de 30 días y años de 365: es una
 * antigüedad orientativa junto a la fecha exacta, no un cálculo legal.
 */
export function ageAmount(ageMs: number): { value: number; unit: AgeUnit } {
  const minutes = Math.floor(Math.abs(ageMs) / 60_000);
  if (minutes < 1) return { value: 0, unit: 'minute' };
  if (minutes < 60) return { value: minutes, unit: 'minute' };
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return { value: hours, unit: 'hour' };
  const days = Math.floor(hours / 24);
  if (days < 30) return { value: days, unit: 'day' };
  if (days < 365) return { value: Math.floor(days / 30), unit: 'month' };
  return { value: Math.floor(days / 365), unit: 'year' };
}

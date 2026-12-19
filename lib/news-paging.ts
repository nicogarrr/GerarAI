/** Tamaño de página del flujo de eventos de noticias (paginación por ?pagina). */
export const NEWS_PAGE_SIZE = 10;

/** Techo de ?pagina: más allá no hay histórico servible y el offset
 *  dispararía un barrido inútil en la API. */
export const NEWS_PAGE_MAX = 1000;

export type NewsLane = 'empresa' | 'macro' | 'gobierno' | 'para-ti' | null;

/**
 * Página pedida en ?pagina, estricta: solo dígitos (con espacios de borde
 * recortados) cuentan como página. `Number.parseInt` aceptaba «2abc» y
 * «2.9» como página 2 en silencio, así que un enlace corrupto o editado a
 * mano aterrizaba en una página que nadie pidió sin señal alguna; ahora
 * cualquier valor que no sea un entero limpio cae a la primera página.
 * Una clave repetida (?pagina=2&pagina=3) llega como array: manda la
 * primera, como el resto de searchParams de la ruta. Por encima del
 * techo se acota a NEWS_PAGE_MAX (el vacío de esa página ya explica que
 * no hay más y enlaza de vuelta a la primera).
 */
export function parseNewsPageParam(value: string | string[] | undefined | null): number {
  const raw = (Array.isArray(value) ? value[0] : value)?.trim() ?? '';
  if (!/^\d+$/.test(raw)) return 1;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < 1) return 1;
  return Math.min(parsed, NEWS_PAGE_MAX);
}

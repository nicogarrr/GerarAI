/**
 * «Ver más» de noticias en la ficha de empresa.
 *
 * La ficha pinta hasta NEWS_PAGE_SIZE (10) eventos por página y en móvil cada
 * fila es una tarjeta de ~380-590 px (medido en prod 2026-12-07, GOOGL a
 * 390 px: la sección de noticias ocupaba 4.902 px, el 36 % de la página). De
 * entrada se ven 3 filas en móvil y 5 en desktop; el resto permanece en el
 * DOM, solo oculto por CSS, para no romper los anclajes de la ficha
 * (#noticias, #dividendos, ...). Limitación conocida: Ctrl+F no encuentra
 * las filas ocultas hasta expandir (la búsqueda ignora display:none).
 *
 * Estas constantes son la fuente única del corte: el CSS que oculta las filas
 * (clases literales n+4 / n+6 en FichaNewsShowMore.tsx, necesarias para que
 * Tailwind las genere) equivale a MOBILE+1 y DESKTOP+1, y los tests de
 * tests/unit/ficha-news-display.test.ts y del componente lo fijan.
 */
export const FICHA_NEWS_SHOW_MORE_MOBILE = 3;
export const FICHA_NEWS_SHOW_MORE_DESKTOP = 5;

/** Filas visibles de entrada según el ancho (md = 768 px de Tailwind). */
export function fichaNewsVisibleCount(total: number, desktop: boolean): number {
    const cap = desktop ? FICHA_NEWS_SHOW_MORE_DESKTOP : FICHA_NEWS_SHOW_MORE_MOBILE;
    return Math.max(0, Math.min(total, cap));
}

/** Filas ocultas tras el corte inicial; 0 cuando no hay «Ver más» que dar. */
export function fichaNewsHiddenCount(total: number, desktop: boolean): number {
    return Math.max(0, total - fichaNewsVisibleCount(total, desktop));
}

/**
 * Alto útil de la lista de la paleta (Ctrl+K / buscador móvil).
 *
 * La lista se acotaba con `max-h-[min(400px,55dvh)]` (globals.css), pero en
 * iOS Safari `dvh` NO se encoge con el teclado virtual: el diálogo nace a
 * `8dvh` del borde superior y la lista baja hasta ~63dvh + el campo, así
 * que el teclado (que tapa el ~40 % inferior) escondía los primeros
 * resultados justo cuando el usuario escribe. Android ya lo mitiga con
 * `interactiveWidget: 'resizes-content'`; iOS solo lo cuenta el
 * visualViewport.
 *
 * Geometría pura: hueco entre el final del campo de búsqueda y el borde
 * inferior VISIBLE (offsetTop + height del visualViewport), con un margen
 * inferior y el mismo techo de 400 px de escritorio. Suelo de 96 px (dos
 * filas) para que la lista nunca desaparezca del todo.
 */
export function paletteListMaxHeight(input: {
    /** Alto visible real (visualViewport.height). */
    visualHeight: number;
    /** Desplazamiento del viewport visible (visualViewport.offsetTop). */
    offsetTop: number;
    /** Alto del viewport de layout (window.innerHeight): base del 8dvh. */
    layoutHeight: number;
}): number {
    const dialogTop = 0.08 * input.layoutHeight;
    const fieldHeight = 56; // .search-input h-14
    const bottomMargin = 16;
    const available = input.offsetTop + input.visualHeight - dialogTop - fieldHeight - bottomMargin;
    return Math.max(96, Math.min(400, Math.floor(available)));
}

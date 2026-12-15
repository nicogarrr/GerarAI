/**
 * Deduplicación de series macro en origen (auditoría 5ab72dc7).
 *
 * Solo OCDE y Banco Mundial deduplicaban al pintar (dedupeSeriesByLabel);
 * el resto de secciones (Eurostat, BCE, BEA, Census, Tesoro, SOFR, BLS,
 * COT, liquidez Fed) pintaba tal cual lo que mandara el backend: la misma
 * serie dos veces, incluso con cifras o periodos incompatibles bajo la
 * misma etiqueta visible, y los avisos de series sin cifra/desfasadas
 * repetían el nombre. Aquí se colapsa una sola vez, al leer, por
 * identidad visible, así filas y conteos derivados cuadran en todas las
 * secciones sin tocar su paginación (no la hay: son listas cortas).
 */

export type MacroSeriesLike = {
    id: string;
    nombre: string;
    unidad: string;
    territorio?: string | null;
    valor: number | null;
    periodo: string | null;
    estado: string;
    actualizado?: string | null;
};

const normalize = (text: string): string => text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();

/**
 * Identidad visible de una serie: nombre, territorio y unidad. El nombre
 * del backend ya incluye el país en OCDE/Banco Mundial («… · España») y
 * la unidad separa series que comparten territorio (paro OCDE en % de la
 * población activa frente a IPC en % interanual; PIB en USD frente a
 * crecimiento en %). Sin nombre, manda el id.
 */
function seriesKey(item: MacroSeriesLike): string | symbol {
    const nombre = normalize(item.nombre ?? '');
    if (!nombre) {
        // Sin nombre manda el id; sin nombre ni id no hay identidad que
        // compartir: cada fila es suya (antes todas colapsaban en «id:»).
        return item.id ? `id:${item.id}` : Symbol('serie-sin-identidad');
    }
    return `${nombre}|${normalize(item.territorio ?? '')}|${normalize(item.unidad ?? '')}`;
}

const hasValue = (item: MacroSeriesLike): boolean =>
    typeof item.valor === 'number' && Number.isFinite(item.valor) && item.periodo !== null
    && (item.estado === 'ok' || item.estado === 'desfasado');

/**
 * Periodo comparable por su fin: «2026-Q3» acaba en septiembre y «2026»
 * en diciembre. Comparar el texto tal cual dejaba «2026-Q3» por encima
 * de «2026-10» (Q > 1) y la copia vieja ganaba a la mensual reciente.
 */
function periodoKey(periodo: string | null): string {
    const match = /^(\d{4})(?:-Q([1-4])|-(\d{2})(?:-\d{2})?)?$/.exec(periodo ?? '');
    if (!match) return periodo ?? '';
    const mes = match[2] ? String(Number(match[2]) * 3).padStart(2, '0') : (match[3] ?? '12');
    return `${match[1]}-${mes}`;
}

const estadoRank = (estado: string): number =>
    estado === 'ok' ? 2 : estado === 'desfasado' ? 1 : 0;

/** La copia que se queda: con cifra, periodo más reciente, estado mejor
 *  y, a igualdad (duplicado exacto), la primera que llegó. */
function wins(candidate: MacroSeriesLike, current: MacroSeriesLike): boolean {
    if (hasValue(candidate) !== hasValue(current)) return hasValue(candidate);
    if (periodoKey(candidate.periodo) !== periodoKey(current.periodo)) {
        return periodoKey(candidate.periodo) > periodoKey(current.periodo);
    }
    if (estadoRank(candidate.estado) !== estadoRank(current.estado)) {
        return estadoRank(candidate.estado) > estadoRank(current.estado);
    }
    return (candidate.actualizado ?? '') > (current.actualizado ?? '');
}

/** Una fila por serie visible, en la posición de su primera aparición. */
export function dedupeMacroSeries<T extends MacroSeriesLike>(items: T[]): T[] {
    const byKey = new Map<string | symbol, T>();
    for (const item of items) {
        const key = seriesKey(item);
        const current = byKey.get(key);
        if (!current || wins(item, current)) byKey.set(key, item);
    }
    return [...byKey.values()];
}

/** Duplicados exactos por identidad (subastas por fecha+CUSIP, tablas
 *  CPI por número de tabla): se queda la primera copia. */
export function dedupeByIdentity<T>(items: T[], identityOf: (item: T) => string): T[] {
    const seen = new Set<string>();
    return items.filter((item) => {
        const identity = identityOf(item);
        // Sin identidad no hay duplicado demostrable: dos subastas del
        // mismo día sin CUSIP (o dos monedas sin símbolo) son dos filas,
        // no una. Colapsarlas por la clave vacía borraba datos.
        if (!identity.trim()) return true;
        if (seen.has(identity)) return false;
        seen.add(identity);
        return true;
    });
}

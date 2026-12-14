/**
 * Ventana del gráfico de NAV de cartera. La ventana se elige por FECHAS (las
 * últimas N fechas del periodo) y solo DESPUÉS se omiten los puntos sin NAV:
 * filtrar antes de cortar colaba datos fuera de la ventana (p. ej. con
 * dates=[2025-12-30..2026-01-02] y un hueco, YTD=2 llegaba a pintar el 31 de
 * diciembre). Un punto sin NAV se omite, jamás se dibuja como 0.
 *
 * Las ventanas son de CALENDARIO (1S = últimos 7 días, 1M = 30, 3M = 90,
 * 6M = 180, 1A = 365, contando el último día), no un número de puntos: las
 * fotos de cartera no son diarias garantizadas (solo días con refresco, sin
 * fines de semana), y «los últimos 30 puntos» podía pintar meses bajo «1M».
 * Con una serie diaria sin huecos el resultado es el mismo que antes.
 */
export type NavPoint = { date: string; value: number };

export function windowNav(dates: string[], nav: (number | null)[], period: string): NavPoint[] {
    if (!dates.length) return [];
    const dayMs = (date: string) => Date.parse(`${date}T00:00:00Z`);
    const latestMs = dayMs(dates.at(-1) as string);
    const latestYear = new Date(latestMs).getUTCFullYear();
    const windowDays: Record<string, number> = { '1S': 7, '1M': 30, '3M': 90, '6M': 180, '1A': 365 };
    const inWindow = (date: string): boolean => {
        if (period === 'Todo') return true;
        if (period === 'YTD') return new Date(dayMs(date)).getUTCFullYear() === latestYear;
        const days = windowDays[period] ?? 30;
        return (latestMs - dayMs(date)) / 86_400_000 < days;
    };
    // Las fechas llegan ordenadas: la ventana es el sufijo que cae dentro.
    let start = dates.length - 1;
    while (start > 0 && inWindow(dates[start - 1])) start -= 1;
    return dates.slice(start).flatMap((date, offset) => {
        const value = nav[start + offset];
        return value == null ? [] : [{ date, value }];
    });
}

/**
 * Serie acotada para pintar: como mucho `maxPoints` puntos conservando el
 * primero, el último y el mínimo/máximo de cada tramo (la forma y los
 * extremos no cambian; solo se deja de pintar cada foto intermedia).
 * Sin acotar, «Todo» con años de fotos diarias mandaba miles de puntos a
 * recharts y miles de filas a la tabla accesible del gráfico: en móvil el
 * panel tardaba segundos en pintarse aunque los datos ya hubieran llegado.
 * No inventa puntos: cada punto devuelto es una foto real de la serie.
 */
export function downsampleNav(points: NavPoint[], maxPoints = 240): NavPoint[] {
    if (maxPoints < 4 || points.length <= maxPoints) return points;
    const buckets = Math.floor((maxPoints - 2) / 2);
    const picked = new Map<number, NavPoint>();
    picked.set(0, points[0]);
    picked.set(points.length - 1, points[points.length - 1]);
    for (let bucket = 0; bucket < buckets; bucket += 1) {
        const start = Math.floor((bucket * points.length) / buckets);
        const end = Math.floor(((bucket + 1) * points.length) / buckets);
        let minIndex = start;
        let maxIndex = start;
        for (let i = start + 1; i < end; i += 1) {
            if (points[i].value < points[minIndex].value) minIndex = i;
            if (points[i].value > points[maxIndex].value) maxIndex = i;
        }
        picked.set(minIndex, points[minIndex]);
        picked.set(maxIndex, points[maxIndex]);
    }
    return [...picked.entries()].sort((a, b) => a[0] - b[0]).map(([, point]) => point);
}

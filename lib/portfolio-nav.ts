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

/** Periodos que el selector puede ofrecer, de ventana corta a larga. */
export const NAV_PERIODS = ['1S', '1M', '3M', '6M', 'YTD', '1A', 'Todo'] as const;
export type NavPeriod = (typeof NAV_PERIODS)[number];

/** Fecha de calendario real (YYYY-MM-DD existente): «2026-02-31» pasaba el
 *  regex y Date.parse lo rodaba a marzo, fechando el punto en un día que
 *  ninguna foto verificó y descuadrando huecos y ventanas. */
export function isNavCalendarDate(date: string | null | undefined): date is string {
    if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return false;
    const parsed = new Date(`${date}T00:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date;
}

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
        return value == null || !isNavCalendarDate(date) ? [] : [{ date, value }];
    });
}

/**
 * Periodos que el selector puede ofrecer de verdad, derivados de la serie
 * real ya cortada por ventana: solo los que pintan al menos dos puntos y
 * sin duplicados. Con 4 fotos de 10 días, 1M/3M/6M/YTD/1A y Todo pintaban
 * exactamente los mismos puntos y el selector ofrecía siete botones para
 * dos gráficos (re-test 7,5): pulsar 1M o Todo no cambiaba nada y la
 * etiqueta prometía un rango que la serie no tiene. Entre ventanas
 * idénticas se queda la más larga («Todo» si entra): es la etiqueta que
 * describe lo pintado sin prometer un mes que no hay. Un periodo con
 * menos de dos puntos tampoco se ofrece (antes salía desactivado, ruido
 * que no se puede usar); si solo queda un rango real, el selector sobra
 * y quien pinta lo oculta.
 */
export function availableNavPeriods(
    periodData: Readonly<Record<string, readonly NavPoint[]>>,
): NavPeriod[] {
    const kept: NavPeriod[] = [];
    const indexBySignature = new Map<string, number>();
    for (const period of NAV_PERIODS) {
        const points = periodData[period] ?? [];
        if (points.length < 2) continue;
        const signature = points.map((point) => `${point.date}:${point.value}`).join('|');
        const previous = indexBySignature.get(signature);
        if (previous === undefined) {
            indexBySignature.set(signature, kept.length);
            kept.push(period);
        } else {
            // Misma serie pintada: gana la ventana más larga, en su sitio.
            kept[previous] = period;
        }
    }
    return kept;
}

/**
 * Periodo que se pinta: el elegido si sigue ofrecido; si no (ventana sin
 * dos puntos o duplicada de otra más larga, p. ej. el 1M inicial con solo
 * 10 días de fotos), «Todo», que pinta la misma serie que el duplicado y
 * es el rango real completo. Sin ningún rango ofrecido devuelve el
 * elegido y el gráfico declara que no hay serie suficiente.
 */
export function effectiveNavPeriod(
    periodData: Readonly<Record<string, readonly NavPoint[]>>,
    selected: string,
): string {
    const available = availableNavPeriods(periodData);
    if ((available as readonly string[]).includes(selected)) return selected;
    return available.includes('Todo') ? 'Todo' : (available.at(-1) ?? selected);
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

/**
 * Hueco sin fotos verificadas: más de 4 días entre dos puntos. Un fin de
 * semana largo (viernes→martes festivo) son 4 días y no es un hueco; 13 días
 * sin foto (auditoría 5ab72dc7: serie hasta el 02/12 valorando el 15/12) sí.
 * El hueco se declara y la línea se corta: jamás se interpola en silencio.
 */
export const NAV_GAP_DAYS = 4;

export type NavGap = { from: string; to: string; days: number };

const navDayMs = (date: string) => Date.parse(`${date}T00:00:00Z`);

export function navGaps(points: readonly NavPoint[]): NavGap[] {
    const gaps: NavGap[] = [];
    for (let i = 1; i < points.length; i += 1) {
        const days = Math.round((navDayMs(points[i].date) - navDayMs(points[i - 1].date)) / 86_400_000);
        if (days > NAV_GAP_DAYS) gaps.push({ from: points[i - 1].date, to: points[i].date, days });
    }
    return gaps;
}

export type NavValuation = {
    /** Día de calendario (YYYY-MM-DD) de la valoración del resumen. */
    date: string | null | undefined;
    /** totalValue del resumen: la misma cifra que Inicio/Cartera. */
    value: number;
    /** false si la valoración está incompleta (FX/precio ausente): ese total
     *  no es comparable con las fotos verificadas y no se dibuja. */
    complete: boolean;
};

export type ExtendedNav = {
    dates: string[];
    nav: (number | null)[];
    /** El último punto es la valoración actual, no una foto verificada. */
    valuationPoint: boolean;
    /** Días entre la última foto verificada y la valoración (0 = mismo día). */
    gapDays: number;
};

/**
 * Prolonga la serie verificada hasta la fecha de valoración con UN punto
 * real: el total del resumen en su fecha. Sin esto el gráfico terminaba en
 * la última foto (02/12) valorando a 15/12, su cifra final no era la de
 * Inicio/Cartera y las ventanas 1M/3M/1A se anclaban a la foto vieja, no a
 * hoy. No inventa sesiones intermedias: si hay hueco, navGaps lo declara y
 * breakNavGaps corta la línea. Mismo día que la última foto: la valoración
 * intradía sustituye ese punto (misma fecha, cifra del resumen).
 */
export function extendNavToValuation(
    dates: readonly string[],
    nav: readonly (number | null)[],
    valuation: NavValuation,
): ExtendedNav {
    const unchanged: ExtendedNav = { dates: [...dates], nav: [...nav], valuationPoint: false, gapDays: 0 };
    const { date, value, complete } = valuation;
    if (!complete || !isNavCalendarDate(date) ||
        !Number.isFinite(value) || value <= 0 || !dates.length) return unchanged;
    const lastDate = dates.at(-1) as string;
    const gapDays = Math.round((navDayMs(date) - navDayMs(lastDate)) / 86_400_000);
    if (!Number.isFinite(gapDays) || gapDays < 0) return unchanged;
    if (gapDays === 0) {
        return { dates: [...dates], nav: [...nav.slice(0, -1), value], valuationPoint: true, gapDays };
    }
    return { dates: [...dates, date], nav: [...nav, value], valuationPoint: true, gapDays };
}

export type NavChartPoint = { date: string; value: number | null };

/**
 * Corta la línea en los huecos reales de `source` insertando un punto sin
 * valor (null) tras el inicio de cada hueco: recharts con connectNulls=false
 * no puentea el tramo sin fotos. Los huecos se miden en la serie completa,
 * no en `points` ya acotada por downsampleNav, para no declarar huecos
 * falsos donde solo se dejaron de pintar fotos intermedias.
 */
export function breakNavGaps(points: readonly NavPoint[], source: readonly NavPoint[] = points): NavChartPoint[] {
    const gaps = navGaps(source);
    if (!gaps.length) return points.map((point) => ({ ...point }));
    const out: NavChartPoint[] = [];
    for (let i = 0; i < points.length; i += 1) {
        out.push({ ...points[i] });
        const next = points[i + 1];
        if (!next) break;
        const gap = gaps.find((g) => g.from >= points[i].date && g.to <= next.date);
        if (gap) {
            const breakDate = new Date(navDayMs(gap.from) + 86_400_000).toISOString().slice(0, 10);
            out.push({ date: breakDate, value: null });
        }
    }
    return out;
}

export type NavFlowJump = {
    /** Fecha de la foto que ya incluye el flujo. */
    date: string;
    previousDate: string;
    /** Flujo externo neto de esa foto (aportación +, retirada −), en divisa base. */
    flow: number;
    /** Variación del valor total entre las dos fotos (flujo + mercado). */
    change: number;
};

/** Materialidad de un flujo para explicar el salto: 1 % del valor anterior.
 *  Por debajo, el movimiento no se distingue del mercado en el gráfico. */
export const NAV_FLOW_JUMP_RATIO = 0.01;

/**
 * Saltos del valor total explicados por flujo externo (aportación o
 * retirada), no por rentabilidad: la serie pinta el total, así que meter
 * dinero dibujaba una subida vertical sin motivo y retirar, una caída,
 * mientras el TWR (que excluye flujos) contaba otra cosa. Cada salto
 * material se declara con su fecha e importe; sin flujo registrado para
 * esa fecha no se atribuye nada. El primer punto visible no cuenta: su
 * salto ocurrió antes de la ventana y no se ve en el gráfico.
 */
export function navFlowJumps(
    points: readonly NavPoint[],
    flows: Readonly<Record<string, number>> | ReadonlyMap<string, number>,
): NavFlowJump[] {
    const flowOf = (date: string): number | undefined =>
        flows instanceof Map ? flows.get(date) : (flows as Readonly<Record<string, number>>)[date];
    const jumps: NavFlowJump[] = [];
    for (let i = 1; i < points.length; i += 1) {
        const previous = points[i - 1];
        const point = points[i];
        const flow = flowOf(point.date);
        if (flow === undefined || !Number.isFinite(flow) || flow === 0) continue;
        if (!Number.isFinite(previous.value) || previous.value <= 0) continue;
        if (Math.abs(flow) < NAV_FLOW_JUMP_RATIO * previous.value) continue;
        jumps.push({
            date: point.date,
            previousDate: previous.date,
            flow,
            change: point.value - previous.value,
        });
    }
    return jumps;
}

export type NavUnseparatedJump = {
    from: string;
    to: string;
    days: number;
    /** Variación del valor total en el tramo (flujo + mercado, sin separar). */
    change: number;
    /** Flujo registrado de la foto final; null si ese punto no trae flujo
     *  (valoración actual o historial sin flujos). */
    flow: number | null;
};

/** Materialidad de un salto que la serie no puede separar: 5 % del valor
 *  anterior ya descontado el flujo registrado. Por debajo es ruido de
 *  mercado entre fotos; por encima, leerlo como rentabilidad de un día
 *  (o como aportación) sería inventar la causa. */
export const NAV_UNSEPARATED_JUMP_RATIO = 0.05;

/**
 * Saltos materiales que la serie NO puede atribuir: el tramo cruza un hueco
 * sin fotos (> NAV_GAP_DAYS) o el punto final no trae flujo registrado
 * (la valoración actual que prolonga la serie, o un historial sin flujos).
 * En un tramo normal entre fotos el residuo tras el flujo es el retorno
 * verificado y no se declara nada; tras un hueco o hasta la valoración,
 * el cambio mezcla mercado y posibles aportaciones/retiradas de los días
 * sin foto, y la nota de hueco/flujo por sí sola no lo decía: la línea
 * subía o caía de golpe sin explicación. Solo se declara el salto y que
 * no se separa; jamás se atribuye a una causa.
 */
export function navUnseparatedJumps(
    points: readonly NavPoint[],
    flows: Readonly<Record<string, number>> | ReadonlyMap<string, number>,
): NavUnseparatedJump[] {
    const flowOf = (date: string): number | undefined =>
        flows instanceof Map ? flows.get(date) : (flows as Readonly<Record<string, number>>)[date];
    const jumps: NavUnseparatedJump[] = [];
    for (let i = 1; i < points.length; i += 1) {
        const previous = points[i - 1];
        const point = points[i];
        if (!Number.isFinite(previous.value) || previous.value <= 0 || !Number.isFinite(point.value)) continue;
        const days = Math.round((navDayMs(point.date) - navDayMs(previous.date)) / 86_400_000);
        const rawFlow = flowOf(point.date);
        const flow = rawFlow !== undefined && Number.isFinite(rawFlow) ? rawFlow : null;
        if (days <= NAV_GAP_DAYS && flow !== null) continue;
        const change = point.value - previous.value;
        const residual = change - (flow ?? 0);
        if (Math.abs(residual) < NAV_UNSEPARATED_JUMP_RATIO * previous.value) continue;
        jumps.push({ from: previous.date, to: point.date, days, change, flow });
    }
    return jumps;
}

/**
 * Reincorpora a la serie acotada los puntos que las notas explican (extremos
 * de un hueco, fecha de un salto por flujo o sin separar): downsampleNav
 * podía dejar fuera justo esa foto y la nota citaba una fecha que ni el
 * gráfico ni su tabla enseñaban, con el sombreado del hueco más ancho que
 * el hueco real. Solo fotos reales de `source`, sin duplicar fechas.
 */
export function preserveNavPoints(
    sampled: readonly NavPoint[],
    source: readonly NavPoint[],
    dates: Iterable<string>,
): NavPoint[] {
    const wanted = new Set(dates);
    if (!wanted.size) return [...sampled];
    const byDate = new Map(sampled.map((point) => [point.date, point]));
    for (const point of source) {
        if (wanted.has(point.date) && !byDate.has(point.date)) byDate.set(point.date, point);
    }
    return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

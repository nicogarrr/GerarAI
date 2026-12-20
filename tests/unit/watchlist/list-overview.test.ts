import { describe, expect, it } from 'vitest';
import { canonicalValueRank, contextualTags, daysUntil, extremeRatioSide, fairValueReading, humanFairValueReason, valuationBreakdown, valueRankCoverage, type ValuationMonitorLike } from '@/lib/watchlist/list-overview';

const rated = (side: 'infravalorada' | 'sobrevalorada', source: 'tesis' | 'motor' = 'motor', label = 'INFERIDO'): ValuationMonitorLike => ({
    fair_value: 120,
    fair_value_publishable: true,
    fair_value_source: source,
    fair_value_label: label,
    valuation_side: side,
});

describe('valuationBreakdown (barra sobre/infravalorados)', () => {
    it('cuenta publicable con lado, orientativo aparte y el resto sin valoración', () => {
        const breakdown = valuationBreakdown([
            rated('sobrevalorada', 'tesis', 'OFICIAL'),
            rated('infravalorada'),
            rated('infravalorada'),
            // No publicable: segmento orientativo propio, no sobre/infravalorado.
            { fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', fair_value_ratio: 0.9 },
            // Publicable sin lado comparable: hay cifra (cobertura), pero
            // no entra en sobre/infravalorados ni como «sin valoración».
            { fair_value: 90, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: null },
            null,
            undefined,
        ]);
        expect(breakdown).toEqual({
            total: 7,
            overvalued: 1,
            undervalued: 2,
            indicative: 1,
            valuedNoSide: 1,
            extreme: 0,
            stale: 0,
            unrated: 2,
            covered: 5,
            // Procedencia de TODOS los cubiertos: suma = covered.
            byThesis: 1,
            byEngine: 4,
            labels: ['OFICIAL', 'INFERIDO'],
            unratedReasons: [{ reason: null, count: 2 }],
        });
    });

    it('lista vacía: todo a cero, sin etiquetas inventadas', () => {
        expect(valuationBreakdown([])).toEqual({
            total: 0, overvalued: 0, undervalued: 0, indicative: 0, valuedNoSide: 0, extreme: 0, stale: 0, unrated: 0, covered: 0, byThesis: 0, byEngine: 0, labels: [], unratedReasons: [],
        });
    });

    it('valor justo no finito o no positivo no cuenta como valorado', () => {
        const breakdown = valuationBreakdown([
            { fair_value: Number.NaN, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada' },
            { fair_value: 0, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'sobrevalorada' },
        ]);
        expect(breakdown.unrated).toBe(2);
        expect(breakdown.covered).toBe(0);
        expect(breakdown.overvalued + breakdown.undervalued).toBe(0);
    });
});

describe('valuationBreakdown cobertura', () => {
    it('segmentos y cobertura suman el total (26 sin valoración de 55)', () => {
        const monitors = [
            ...Array.from({ length: 20 }, () => rated('infravalorada')),
            ...Array.from({ length: 9 }, () => ({ fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo' as const, fair_value_label: 'INFERIDO', valuation_side: null, fair_value_ratio: 0.9 })),
            ...Array.from({ length: 26 }, () => null),
        ];
        const breakdown = valuationBreakdown(monitors);
        expect(breakdown.total).toBe(55);
        expect(breakdown.covered).toBe(29);
        expect(breakdown.unrated).toBe(26);
        expect(breakdown.covered + breakdown.unrated).toBe(breakdown.total);
    });
});

describe('puesto canónico único (cabecera = filas)', () => {
    const rank = (quintile: number) => ({ quintile, cheaper_than_pct: 50, peers: 300 });
    // NonNullable: el helper siempre devuelve objeto; con el `| null |
    // undefined` de ValuationMonitorLike, el spread de abajo degradaba
    // fair_value a opcional y dejaba de cumplir el contrato.
    const publishable = (quintile: number | null): NonNullable<ValuationMonitorLike> => ({
        fair_value: 120, fair_value_publishable: true, fair_value_source: 'motor',
        fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', fair_value_ratio: 1.2,
        valuation_rank: quintile === null ? null : rank(quintile),
    });
    const indicative = (quintile: number | null): NonNullable<ValuationMonitorLike> => ({
        fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo',
        fair_value_label: 'INFERIDO', valuation_side: null, fair_value_ratio: 0.9,
        valuation_rank: quintile === null ? null : rank(quintile),
    });

    it('un rank sin cifra visible, caducado o fuera de banda no cuenta ni se pinta', () => {
        // Sin cifra: la fila dice «sin valoración»; su rank no puede inflar la cabecera.
        expect(canonicalValueRank({ fair_value: null, fair_value_publishable: false, fair_value_source: null, fair_value_label: 'Sin valor justo', valuation_side: null, valuation_rank: rank(1) })).toBeNull();
        // Caducada: cifra visible con fecha, sin puesto vigente.
        expect(canonicalValueRank({ ...publishable(1), fair_value_stale: true })).toBeNull();
        // Extremo publicable (27x): orientación con aviso, sin puesto.
        expect(canonicalValueRank({ ...publishable(1), fair_value_ratio: 27 })).toBeNull();
        // Extremo orientativo en cuarentena: ni cifra ni puesto.
        expect(canonicalValueRank({ ...indicative(5), fair_value_ratio: 27 })).toBeNull();
        expect(canonicalValueRank(publishable(1))).toEqual(rank(1));
        expect(canonicalValueRank(indicative(5))).toEqual(rank(5));
    });

    it('ranked nunca supera a covered: 21/55 (8 orientativos), no 26/55', () => {
        const monitors: ValuationMonitorLike[] = [
            ...Array.from({ length: 13 }, () => publishable(1)),
            ...Array.from({ length: 8 }, () => indicative(5)),
            ...Array.from({ length: 2 }, () => indicative(null)),
            // Ranks huérfanos de filas sin cifra: antes sumaban 26 con puesto
            // frente a 23 con cifra; ahora no entran en ningún conteo.
            ...Array.from({ length: 3 }, () => ({ fair_value: null, fair_value_publishable: false, fair_value_source: null, fair_value_label: 'Sin valor justo', valuation_side: null, valuation_rank: rank(1) }) as ValuationMonitorLike),
            ...Array.from({ length: 29 }, () => null),
        ];
        expect(monitors).toHaveLength(55);
        expect(valueRankCoverage(monitors)).toEqual({
            ranked: 21, cheap: 13, dear: 8, peers: 300, indicative: 8, covered: 23, unranked: 2,
        });
        const breakdown = valuationBreakdown(monitors);
        expect(breakdown.covered).toBe(23);
        expect(breakdown.unrated).toBe(32);
    });
});

describe('contextualTags (etiquetas de fila)', () => {
    const base = { low52w: 100, high52w: 200, has52wHistory: true, nextEarningsDate: null, todayIso: '2026-12-12' };

    it('cerca del mínimo y del máximo de 52 semanas (umbral 2 %)', () => {
        expect(contextualTags({ ...base, price: 101 })).toEqual([{ kind: 'near-low-52w' }]);
        expect(contextualTags({ ...base, price: 197 })).toEqual([{ kind: 'near-high-52w' }]);
        expect(contextualTags({ ...base, price: 150 })).toEqual([]);
    });

    it('sin historial suficiente o sin precio no hay etiqueta de rango', () => {
        expect(contextualTags({ ...base, price: 101, has52wHistory: false })).toEqual([]);
        expect(contextualTags({ ...base, price: null })).toEqual([]);
        expect(contextualTags({ ...base, price: 101, low52w: null, high52w: null })).toEqual([]);
    });

    it('resultados en 0–7 días; fuera de ventana o en pasado, nada', () => {
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-12' }))
            .toEqual([{ kind: 'earnings-soon', days: 0 }]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-19' }))
            .toEqual([{ kind: 'earnings-soon', days: 7 }]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-20' })).toEqual([]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-01' })).toEqual([]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: 'no-es-fecha' })).toEqual([]);
    });
});

describe('daysUntil', () => {
    it('días naturales entre fechas ISO', () => {
        expect(daysUntil('2026-12-19', '2026-12-12')).toBe(7);
        expect(daysUntil(null, '2026-12-12')).toBeNull();
        expect(daysUntil('2026-13-40', '2026-12-12')).toBeNull();
    });
});

describe('fairValueReading (valor justo por fila)', () => {
    const base = { fair_value_label: 'INFERIDO', valuation_side: 'infravalorada' as const, currency: 'USD', fair_value_as_of: '2026-12-10' };
    it('publicable: cifra y margen de seguridad frente al precio', () => {
        const r = fairValueReading({ ...base, fair_value: 125, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD');
        expect(r.kind).toBe('publishable');
        expect(r.value).toBe(125);
        expect(r.margin).toBeCloseTo(0.2);
    });
    it('orientativo: cifra etiquetada inferida, sin margen decisorio', () => {
        const r = fairValueReading({ ...base, fair_value: 80, fair_value_publishable: false, fair_value_source: 'motor_orientativo' }, 100, 'USD');
        expect(r.kind).toBe('indicative');
        expect(r.value).toBe(80);
        expect(r.margin).toBeNull();
        expect(r.extreme).toBe(false);
        expect(r.ratio).toBeCloseTo(0.8);
        expect(r.sanity).toBe('ok');
    });
    it('fuera de banda 0,2x-5x o divisa distinta: cifra sin margen imposible', () => {
        const extreme = fairValueReading({ ...base, fair_value: 2700, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD');
        expect(extreme.value).toBe(2700);
        expect(extreme.margin).toBeNull();
        expect(extreme.extreme).toBe(true);
        expect(extreme.ratio).toBeCloseTo(27);
        expect(extreme.sanity).toBe('extreme');
        // Extremo = orientativo aunque la fuente lo declare publicable.
        expect(extreme.kind).toBe('indicative');
        // Sin precio local manda el ratio del backend: 0,12x no se lee
        // publicable ni con margen/potencial.
        const low = fairValueReading(
            { ...base, fair_value: 12, fair_value_publishable: true, fair_value_source: 'motor', fair_value_ratio: 0.12 },
            null, null,
        );
        expect(low.extreme).toBe(true);
        expect(low.kind).toBe('indicative');
        expect(low.margin).toBeNull();
        expect(low.ratio).toBeCloseTo(0.12);
        const fx = fairValueReading({ ...base, fair_value: 125, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'EUR');
        expect(fx.margin).toBeNull();
        expect(fx.ratio).toBeNull();
        expect(fx.sanity).toBe('unknown');
    });
    it('cuarentena: extremo no publicable sin cifra ni ratio, con motivo; dentro de banda visible', () => {
        for (const fair of [2700, 12]) {
            const r = fairValueReading({ ...base, fair_value: fair, fair_value_publishable: false, fair_value_source: 'motor_orientativo' }, 100, 'USD');
            expect(r.kind).toBe('none');
            expect(r.value).toBeNull();
            expect(r.ratio).toBeNull();
            expect(r.margin).toBeNull();
            expect(r.extreme).toBe(true);
            expect(r.quarantined).toBe(true);
            expect(r.reason).toMatch(/cuarentena/);
        }
        // Sin precio local manda el ratio del backend también en cuarentena.
        const backend = fairValueReading({ ...base, fair_value: 2700, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_ratio: 27 }, null, null);
        expect(backend.quarantined).toBe(true);
        expect(backend.value).toBeNull();
        // Orientativo dentro de banda: cifra etiquetada, sin cuarentena.
        const inside = fairValueReading({ ...base, fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo' }, 100, 'USD');
        expect(inside).toMatchObject({ kind: 'indicative', value: 90, quarantined: false });
        // Cabecera: cuarentena = sin valoración con motivo + extremo, no cubierto.
        const breakdown = valuationBreakdown([
            { fair_value: 2700, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', fair_value_ratio: 27 },
            rated('infravalorada'),
        ]);
        expect(breakdown).toMatchObject({ total: 2, unrated: 1, indicative: 0, covered: 1, extreme: 1, undervalued: 1 });
        expect(breakdown.unratedReasons[0].reason).toMatch(/cuarentena/);
    });
    it('no publicable sin ratio comparable: se retiene con motivo, no se pinta orientativo', () => {
        // Precio en otra divisa y sin ratio del backend: no se puede
        // demostrar que la cifra esté dentro de 0,2x-5x (re-test 20-dic:
        // extremos 0,1x / 12,7x visibles en Watchlist pese a la cuarentena
        // de Explorar/Inicio). Misma puerta que el comparador.
        for (const [price, currency] of [[100, 'EUR'], [null, null]] as const) {
            const r = fairValueReading(
                { ...base, fair_value: 1270, fair_value_publishable: false, fair_value_source: 'motor_orientativo' },
                price, currency,
            );
            expect(r).toMatchObject({ kind: 'none', value: null, ratio: null, margin: null, quarantined: true, extreme: false });
            expect(r.reason).toMatch(/precio comparable/);
        }
        // Con ratio del backend dentro de banda sí se enseña orientativo,
        // con el motivo de no publicable visible por defecto.
        const inside = fairValueReading(
            { ...base, fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_ratio: 0.9 },
            null, null,
        );
        expect(inside).toMatchObject({ kind: 'indicative', value: 90, quarantined: false });
        expect(inside.reason).toMatch(/no es publicable/);
        // La publicable revisada sin ratio comparable se sigue enseñando
        // (sin margen): retenerla escondería una cifra firme por un hueco
        // de precio, no por un extremo.
        const firm = fairValueReading(
            { ...base, fair_value: 125, fair_value_publishable: true, fair_value_source: 'motor' },
            100, 'EUR',
        );
        expect(firm).toMatchObject({ kind: 'publishable', value: 125, margin: null, ratio: null, quarantined: false });
        // Cabecera: retenida = sin valoración con su motivo, no cubierta.
        const breakdown = valuationBreakdown([
            { fair_value: 1270, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_label: 'INFERIDO', valuation_side: null },
        ]);
        expect(breakdown).toMatchObject({ total: 1, unrated: 1, indicative: 0, covered: 0, extreme: 0 });
        expect(breakdown.unratedReasons[0].reason).toMatch(/precio comparable/);
    });
    it('extremo se capa por lado: 12,5x y 0,08x no van como titular preciso', () => {
        expect(extremeRatioSide(12.5)).toBe('above');
        expect(extremeRatioSide(0.08)).toBe('below');
        expect(extremeRatioSide(5)).toBeNull();
        expect(extremeRatioSide(0.2)).toBeNull();
        expect(extremeRatioSide(1)).toBeNull();
        expect(extremeRatioSide(null)).toBeNull();
        expect(extremeRatioSide(Number.NaN)).toBeNull();
    });
    it('banda de cordura: múltiplo o mitad del precio se marca revisar', () => {
        const high = fairValueReading({ ...base, fair_value: 300, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD');
        expect(high.ratio).toBeCloseTo(3);
        expect(high.sanity).toBe('review');
        expect(high.extreme).toBe(false);
        // 0,4x: el margen sería -150 %; fuera en la raíz (ni se pinta ni
        // ordena), la fila enseña el múltiplo de cordura.
        const low = fairValueReading({ ...base, fair_value: 40, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD');
        expect(low.ratio).toBeCloseTo(0.4);
        expect(low.sanity).toBe('review');
        expect(low.margin).toBeNull();
        // Exactamente 0,5x = -100 %: también fuera.
        expect(fairValueReading({ ...base, fair_value: 50, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD').margin).toBeNull();
        const normal = fairValueReading({ ...base, fair_value: 125, fair_value_publishable: true, fair_value_source: 'motor' }, 100, 'USD');
        expect(normal.sanity).toBe('ok');
    });
    it('sin cifra: none con el motivo del backend, nunca inventada', () => {
        const r = fairValueReading({ ...base, fair_value: null, fair_value_publishable: false, fair_value_source: null, fair_value_reason: 'faltan ingresos' }, 100, 'USD');
        expect(r).toMatchObject({ kind: 'none', value: null, margin: null, reason: 'faltan ingresos' });
        expect(fairValueReading(null, 100, 'USD').kind).toBe('none');
    });
});

describe('fairValueReading divisa declarada del valor justo', () => {
    it('fair_value_currency manda sobre la divisa de la empresa: sin comparación cruzada', () => {
        const base: ValuationMonitorLike = {
            fair_value: 120, fair_value_publishable: true, fair_value_source: 'motor',
            fair_value_label: 'INFERIDO', valuation_side: null, currency: 'USD',
            fair_value_currency: 'EUR',
        };
        const r = fairValueReading(base, 100, 'USD');
        expect(r.currency).toBe('EUR');
        expect(r.ratio).toBeNull();
        expect(r.margin).toBeNull();
    });
});

describe('valuationBreakdown motivos sin valoración', () => {
    it('agrupa el motivo exacto del backend y declara el ausente, sin inventar', () => {
        const noValue = (reason: string | null): ValuationMonitorLike => ({
            fair_value: null, fair_value_publishable: false, fair_value_source: null,
            fair_value_label: 'Sin valor justo', valuation_side: null, fair_value_reason: reason,
        });
        const breakdown = valuationBreakdown([
            noValue('No hay tesis publicada y no hay ninguna valoración del motor guardada para esta empresa.'),
            noValue('No hay tesis publicada y no hay ninguna valoración del motor guardada para esta empresa.'),
            noValue('faltan revenue, shares_diluted'),
            null,
            rated('infravalorada'),
        ]);
        expect(breakdown.unrated).toBe(4);
        expect(breakdown.covered).toBe(1);
        expect(breakdown.unratedReasons).toEqual([
            { reason: 'No hay tesis publicada y no hay ninguna valoración del motor guardada para esta empresa.', count: 2 },
            { reason: 'faltan revenue, shares_diluted', count: 1 },
            { reason: null, count: 1 },
        ]);
        expect(breakdown.unratedReasons.reduce((sum, entry) => sum + entry.count, 0)).toBe(breakdown.unrated);
    });
});

describe('valuationBreakdown extremos y caducados (cabecera = fila = tarjeta)', () => {
    it('fuera de banda o caducado nunca cuenta sobre/infra aunque traiga lado', () => {
        const breakdown = valuationBreakdown([
            // Extremo 27x con lado heredado: su fila dice orientación sin margen.
            { fair_value: 2700, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', fair_value_ratio: 27 },
            { fair_value: 10, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'sobrevalorada', fair_value_ratio: 0.1 },
            // Caducado publicable con lado: sin juicio vigente.
            { fair_value: 120, fair_value_publishable: true, fair_value_source: 'tesis', fair_value_label: 'OFICIAL', valuation_side: 'infravalorada', fair_value_ratio: 1.2, fair_value_stale: true },
            rated('infravalorada'),
        ]);
        expect(breakdown.overvalued).toBe(0);
        expect(breakdown.undervalued).toBe(1);
        // Los dos extremos cuentan como orientativos, no como juicio.
        expect(breakdown.indicative).toBe(2);
        expect(breakdown.valuedNoSide).toBe(0);
        expect(breakdown.extreme).toBe(2);
        expect(breakdown.stale).toBe(1);
        expect(breakdown.covered).toBe(4);
        expect(breakdown.byThesis + breakdown.byEngine).toBe(breakdown.covered);
        expect(breakdown.covered + breakdown.unrated).toBe(breakdown.total);
    });

    it('fairValueReading caducado: cifra visible, sin margen', () => {
        const r = fairValueReading(
            { fair_value: 125, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada', currency: 'USD', fair_value_stale: true },
            100, 'USD',
        );
        expect(r.value).toBe(125);
        expect(r.stale).toBe(true);
        expect(r.margin).toBeNull();
    });
});

describe('humanFairValueReason (códigos internos nunca en pantalla)', () => {
    it('traduce códigos conocidos y degrada los desconocidos sin pintar el código', () => {
        expect(humanFairValueReason('not_publishable')).toBe('la valoración no es publicable todavía');
        expect(humanFairValueReason('insufficient_data')).toBe('faltan datos para valorar');
        expect(humanFairValueReason('codigo_raro_123')).toBe('sin valoración disponible');
        expect(humanFairValueReason('not_publishable, insufficient_data')).toBe('la valoración no es publicable todavía · faltan datos para valorar');
        expect(humanFairValueReason('TimeoutError: monitor_request_timeout')).toBe('no se pudo completar la consulta a tiempo');
    });
    it('la prosa del backend pasa tal cual y el vacío es null', () => {
        expect(humanFairValueReason('No hay tesis publicada y no hay valoración del motor.'))
            .toBe('No hay tesis publicada y no hay valoración del motor.');
        expect(humanFairValueReason('  ')).toBeNull();
        expect(humanFairValueReason(null)).toBeNull();
    });
    it('sin ficha de empresa cuenta como sin valoración con motivo, no como sin respuesta', () => {
        // El backend devuelve item explícito (no_company_record) en vez de
        // omitir el ticker: el desglose lo cuenta en unrated con su motivo
        // y el total cuadra con la lista, sin segmento «sin respuesta».
        const monitor = { fair_value: null, fair_value_publishable: false, fair_value_source: null, fair_value_label: 'Sin valor justo', valuation_side: null, fair_value_reason: 'no_company_record' } as ValuationMonitorLike;
        expect(humanFairValueReason('no_company_record')).toBe('aún no hay ficha de la empresa para valorarla');
        const breakdown = valuationBreakdown([monitor]);
        expect(breakdown.total).toBe(1);
        expect(breakdown.unrated).toBe(1);
        expect(breakdown.covered).toBe(0);
        expect(breakdown.unratedReasons)
            .toEqual([{ reason: 'aún no hay ficha de la empresa para valorarla', count: 1 }]);
    });
    it('fairValueReading y el desglose no propagan el código crudo', () => {
        const monitor = { fair_value: null, fair_value_publishable: false, fair_value_source: null, fair_value_label: '', valuation_side: null, fair_value_reason: 'not_publishable' } as ValuationMonitorLike;
        expect(fairValueReading(monitor, 100, 'USD').reason).toBe('la valoración no es publicable todavía');
        expect(valuationBreakdown([monitor]).unratedReasons)
            .toEqual([{ reason: 'la valoración no es publicable todavía', count: 1 }]);
    });
});

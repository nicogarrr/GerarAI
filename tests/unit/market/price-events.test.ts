import { describe, expect, it } from 'vitest';
import { barsSince, detectMovements, eventsInRange, markerSize, movementEvents, markersByDay, targetDistancePercent, volumeSpikeFlags, type PriceEvent , summarizeDay, barDayChange, chartClickDay } from '@/lib/market/price-events';

const day = (i: number) => new Date(Date.UTC(2026, 0, 1) + i * 86_400_000).toISOString().slice(0, 10);

describe('Precio y eventos: cálculos del gráfico de la ficha', () => {
    it('marca el volumen ≥ 2,5× la media de las 60 sesiones anteriores', () => {
        const bars = Array.from({ length: 70 }, (_, i) => ({ date: day(i), close: 10, volume: 100 }));
        bars[65] = { ...bars[65], volume: 260 };
        bars[66] = { ...bars[66], volume: 240 };
        const flags = volumeSpikeFlags(bars);
        expect(flags[65]).toBe(true);
        expect(flags[66]).toBe(false);
        expect(flags[5]).toBe(false); // sin historia suficiente no se marca
    });

    it('distancia al objetivo en % frente al último precio (sin inventar si falta un dato)', () => {
        expect(targetDistancePercent(135, 90)).toBe(50);
        expect(targetDistancePercent(173.17, 113.79)).toBe(52.18);
        expect(targetDistancePercent(80, 100)).toBe(-20);
        expect(targetDistancePercent(null, 100)).toBeNull();
        expect(targetDistancePercent(135, null)).toBeNull();
        expect(targetDistancePercent(0, 100)).toBeNull();
        expect(targetDistancePercent(135, 0)).toBeNull();
    });

    it('filtra eventos al tramo visible, más recientes primero, y junta los días con varios', () => {
        const events: PriceEvent[] = [
            { id: 'a', date: '2026-03-01', kind: 'results', title: 'Resultados', source: 'NASDAQ' },
            { id: 'b', date: '2026-03-01', kind: 'news', title: 'Noticia', source: 'Reuters' },
            { id: 'c', date: '2026-04-10', kind: 'ex_dividend', title: 'Ex-dividendo', source: 'fmp' },
            { id: 'd', date: '2025-12-01', kind: 'filing', title: '10-Q', source: 'SEC' },
        ];
        const inRange = eventsInRange(events, '2026-01-01', '2026-06-30');
        expect(inRange.map((e) => e.id)).toEqual(['c', 'b', 'a']);
        const markers = markersByDay(inRange, new Set());
        expect(markers).toHaveLength(2);
        expect(markers[0]).toMatchObject({ date: '2026-03-01', count: 2, text: '2', kinds: ['results', 'news'] });
        expect(markersByDay(inRange, new Set(['news']))[0]).toMatchObject({ count: 1, text: 'R' });
    });

    it('tamaño de marcador: techo razonable y acotado por el espaciado entre barras', () => {
        // Sin espaciado conocido: techo absoluto, ya por debajo del
        // histórico 1 / 1,4 que dibujaba puntos gigantes en rangos cortos.
        expect(markerSize(1, true)).toBe(0.65);
        expect(markerSize(5, true)).toBe(0.85);
        expect(markerSize(1, false)).toBe(0.5);
        expect(markerSize(5, false)).toBe(0.65);
        // 1M en escritorio (~22 sesiones en 900 px, espaciado ~40 px): el
        // multiplicador deja el punto en ~10 px, no en decenas.
        expect(markerSize(1, true, 40)).toBeCloseTo(0.25);
        expect(markerSize(5, true, 40)).toBeCloseTo(13 / 40);
        // Rangos densos (espaciado pequeño): manda el techo, nunca crece.
        expect(markerSize(1, true, 4)).toBe(0.65);
        expect(markerSize(5, false, 2)).toBe(0.65);
        // Un día con muchos eventos nunca queda más pequeño que uno con uno.
        expect(markerSize(5, false, 40)).toBeGreaterThan(markerSize(1, false, 40));
        // Espaciado inválido = sin acotar por espaciado.
        expect(markerSize(1, true, Number.NaN)).toBe(0.65);
        expect(markerSize(1, true, 0)).toBe(0.65);
    });

    it('«Desde compra» empieza en la fecha de la primera compra', () => {
        const bars = [{ date: '2024-01-02' }, { date: '2024-03-04' }, { date: '2024-05-06' }];
        expect(barsSince(bars, '2024-03-04').map((b) => b.date)).toEqual(['2024-03-04', '2024-05-06']);
        expect(barsSince(bars, null)).toHaveLength(3);
    });

    it('¿Por qué se movió?: detecta movimientos y dice qué pasó o «Sin noticias ese día», sin afirmar la causa', () => {
        const bars = Array.from({ length: 40 }, (_, i) => ({ date: day(i), close: 100 * (1 + (i % 2 ? 0.005 : -0.005)), volume: 1000 }));
        bars[30] = { date: day(30), close: bars[29].close * 1.06, volume: 1000 }; // +6 %: supera 4 % y 2,5 σ
        bars[35] = { date: day(35), close: bars[34].close, volume: 3000 }; // solo volumen 3×
        const moves = detectMovements(bars);
        expect(moves.map((m) => [m.date, m.byPrice, m.byVolume])).toEqual([[day(30), true, false], [day(31), true, false], [day(35), false, true]]);
        const news: PriceEvent[] = [{ id: 'n', date: day(29), kind: 'news', title: 'Sube la guía', source: 'Reuters' }];
        const [first, , third] = movementEvents(moves, news);
        expect(first.kind).toBe('movement');
        expect(first.title).toContain('+6,0 %');
        expect(first.detail).toContain('Puede explicarlo');
        expect(first.detail).toContain('Sube la guía (Reuters)');
        expect(third.title).toContain('volumen 3× la media');
        expect(third.detail).toMatch(/^Sin noticias ese día/);
        expect(`${first.title}${first.detail}`).not.toMatch(/porque|causa|debido/i);
    });
});

describe('panel del día (puntos clicables)', () => {
    const many: PriceEvent[] = [
        ...Array.from({ length: 14 }, (_, i) => ({ id: `n${i}`, date: '2026-12-10', kind: 'news' as const, title: `Noticia ${i}`, source: 'Reuters' })),
        { id: 'r1', date: '2026-12-10', kind: 'results', title: 'Resultados Q3', source: 'SEC', source_url: 'https://example.com' },
        { id: 'f1', date: '2026-12-10', kind: 'filing', title: '8-K', source: 'SEC' },
        { id: 'x1', date: '2026-12-11', kind: 'news', title: 'Otro día', source: 'Reuters' },
    ];
    it('agrupa sin ruido: materiales primero y el resto se cuenta, no se lista', () => {
        const summary = summarizeDay(many, '2026-12-10');
        expect(summary.total).toBe(16);
        expect(summary.shown.map((e) => e.id)).toEqual(['r1', 'f1', 'n0', 'n1', 'n2']);
        expect(summary.rest).toBe(11);
    });
    it('día sin eventos: resumen vacío honesto', () => {
        expect(summarizeDay(many, '2026-12-09')).toEqual({ total: 0, shown: [], rest: 0 });
    });
    it('cierre y variación del día desde las velas; sin previa no se inventa', () => {
        const bars = [{ date: '2026-12-09', close: 25 }, { date: '2026-12-10', close: 23.91 }];
        expect(barDayChange(bars, '2026-12-10')).toEqual({ close: 23.91, changePct: -4.36 });
        expect(barDayChange(bars, '2026-12-09')).toEqual({ close: 25, changePct: null });
        expect(barDayChange(bars, '2026-12-12')).toBeNull();
    });
});

describe('chartClickDay', () => {
    it('acepta string diaria, timestamp horario y BusinessDay; el resto es null', () => {
        expect(chartClickDay('2026-12-10')).toBe('2026-12-10');
        expect(chartClickDay({ year: 2026, month: 12, day: 10 })).toBe('2026-12-10');
        expect(chartClickDay(Date.UTC(2026, 11, 10, 15) / 1000)).toBe('2026-12-10');
        expect(chartClickDay(null)).toBeNull();
        expect(chartClickDay('ayer')).toBeNull();
        expect(chartClickDay({ year: 2026 })).toBeNull();
        expect(chartClickDay(Number.NaN)).toBeNull();
    });
});

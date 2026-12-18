// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { canonicalCutoff, normalizeSessionDate, priceSessionDate } from '@/lib/market/canonical-cutoff';

// Lunes 2026-12-14 05:52 ET (10:52 UTC), antes de abrir: el corte
// canónico es el cierre del viernes 2026-12-11 en TODAS las superficies.
const mondayPre = Date.UTC(2026, 11, 14, 10, 52);

describe('canonicalCutoff (una sola fecha de corte declarada)', () => {
    it('el corte es la última sesión exigible, no la moda ni la fecha más reciente', () => {
        // Mayoría vieja con una fila fresca: antes Explorar declaraba la
        // moda (10 dic) y otra superficie la reciente (11 dic).
        const cut = canonicalCutoff(['2026-12-10', '2026-12-10', '2026-12-11'], mondayPre);
        expect(cut.cutoff).toBe('2026-12-11');
        expect(cut.atOrAfterCutoff).toBe(1);
        expect(cut.older).toBe(2);
        expect(cut.oldestOlder).toBe('2026-12-10');
        expect(cut.latestOlder).toBe('2026-12-10');
        expect(cut.complete).toBe(false);
    });

    it('todos en el corte: foto completa con una sola fecha', () => {
        const cut = canonicalCutoff(['2026-12-11', '2026-12-11'], mondayPre);
        expect(cut).toMatchObject({ cutoff: '2026-12-11', dated: 2, undated: 0, older: 0, complete: true });
    });

    it('una sesión posterior al corte (en curso o plaza ya en mañana) no es mezcla', () => {
        const cut = canonicalCutoff(['2026-12-11', '2026-12-14'], mondayPre);
        expect(cut.atOrAfterCutoff).toBe(2);
        expect(cut.older).toBe(0);
        expect(cut.complete).toBe(true);
        expect(cut.latest).toBe('2026-12-14');
    });

    it('sin fecha, imposible o futura más allá del margen: sin sesión, nunca inventada', () => {
        const cut = canonicalCutoff([null, undefined, '', '2026-02-30', '11/12/2026', '2026-12-20'], mondayPre);
        expect(cut.dated).toBe(0);
        expect(cut.undated).toBe(6);
        expect(cut.complete).toBe(false);
        expect(cut.oldest).toBeNull();
    });

    it('mezcla con sin-fecha: los conteos suman el total', () => {
        const cut = canonicalCutoff(['2026-12-11', '2026-12-09', null], mondayPre);
        expect(cut.atOrAfterCutoff + cut.older + cut.undated).toBe(cut.total);
        expect(cut.oldestOlder).toBe('2026-12-09');
    });

    it('sin precios no se declara corte de un conjunto vacío', () => {
        expect(canonicalCutoff([], mondayPre)).toMatchObject({ total: 0, dated: 0, complete: false });
    });

    it('el mismo conjunto declara el mismo corte en cualquier superficie', () => {
        const values = ['2026-12-11', '2026-12-10'];
        expect(canonicalCutoff(values, mondayPre).cutoff)
            .toBe(canonicalCutoff([...values].reverse(), mondayPre).cutoff);
    });
});

describe('normalizeSessionDate / priceSessionDate', () => {
    it('acepta la fecha y el prefijo de un ISO con hora; rechaza imposibles', () => {
        expect(normalizeSessionDate('2026-12-11')).toBe('2026-12-11');
        expect(normalizeSessionDate('2026-12-11T21:00:00Z')).toBe('2026-12-11');
        expect(normalizeSessionDate('2026-11-31')).toBeNull();
        expect(normalizeSessionDate('ayer')).toBeNull();
        expect(normalizeSessionDate(null)).toBeNull();
    });

    it('la sesión declarada manda; sin ella, el día ET del timestamp', () => {
        // 2026-12-12 02:00 UTC = 21:00 ET del 11: sesión del 11, no del 12.
        const stamp = Date.UTC(2026, 11, 12, 2, 0) / 1000;
        expect(priceSessionDate({ priceAsOf: '2026-12-10', priceTimestamp: stamp })).toBe('2026-12-10');
        expect(priceSessionDate({ priceAsOf: null, priceTimestamp: stamp })).toBe('2026-12-11');
        expect(priceSessionDate({ priceAsOf: '2026-02-30', priceTimestamp: null })).toBeNull();
        expect(priceSessionDate({})).toBeNull();
    });
});

/**
 * Lote 7: reserva del auditor sobre la PR #7339.
 *
 * 1) Fronteras exactas de las ventanas de windowNav (1S=7, 1M=30, 3M=90,
 *    6M=180, 1A=365 dias de calendario y defecto 30): la regla es
 *    (ultimo - fecha) < N dias, estricto. Un punto a EXACTAMENTE N dias
 *    queda FUERA (mata el mutante < -> <=); uno a N-1 dias entra (mata los
 *    mutantes de cada constante +1/-1 y del defecto 30 -> 7).
 *
 * 2) Mutante de encodeURIComponent en logoSources: un ticker con caracter
 *    a escapar debe ir codificado en la URL (mata encodeURIComponent -> raw).
 */
import { describe, expect, it } from 'vitest';

import { windowNav } from '@/lib/portfolio-nav';
import { logoSources } from '@/lib/logos/logo-sources';

describe('windowNav: fronteras de las ventanas', () => {
    const pt = (date: string, value = 1) => ({ date, value });
    const navOf = (dates: string[]) => dates.map(() => 1);

    it('1S = 7 dias: a 7 dias exactos FUERA, a 6 DENTRO', () => {
        const dates = ['2025-12-31', '2026-01-01', '2026-01-02', '2026-01-08'];
        const out = windowNav(dates, navOf(dates), '1S');
        expect(out.map((p) => p.date)).toEqual(['2026-01-02', '2026-01-08']);
    });

    it('1M = 30 dias: a 30 exactos FUERA, a 29 DENTRO', () => {
        const dates = ['2025-12-30', '2026-01-01', '2026-01-02', '2026-01-31'];
        const out = windowNav(dates, navOf(dates), '1M');
        expect(out.map((p) => p.date)).toEqual(['2026-01-02', '2026-01-31']);
    });

    it('3M = 90 dias: a 90 exactos FUERA, a 89 DENTRO', () => {
        const dates = ['2025-12-15', '2026-01-01', '2026-01-02', '2026-04-01'];
        const out = windowNav(dates, navOf(dates), '3M');
        expect(out.map((p) => p.date)).toEqual(['2026-01-02', '2026-04-01']);
    });

    it('6M = 180 dias: a 180 exactos FUERA, a 179 DENTRO', () => {
        const dates = ['2025-12-20', '2026-01-02', '2026-01-03', '2026-07-01'];
        const out = windowNav(dates, navOf(dates), '6M');
        expect(out.map((p) => p.date)).toEqual(['2026-01-03', '2026-07-01']);
    });

    it('1A = 365 dias: a 365 exactos FUERA, a 364 DENTRO', () => {
        const dates = ['2025-12-15', '2026-01-01', '2026-01-02', '2027-01-01'];
        const out = windowNav(dates, navOf(dates), '1A');
        expect(out.map((p) => p.date)).toEqual(['2026-01-02', '2027-01-01']);
    });

    it('periodo desconocido = 30 dias, no 7: a 29 entra y a 30 no', () => {
        const dates = ['2026-01-01', '2026-01-02', '2026-01-08', '2026-01-31'];
        const out = windowNav(dates, navOf(dates), 'LOQUESEA');
        // Con defecto 7 (mutante) 2026-01-02 (a 29 dias) quedaria fuera.
        expect(out.map((p) => p.date)).toEqual(['2026-01-02', '2026-01-08', '2026-01-31']);
    });

    it('YTD: el ultimo dia del ano anterior queda fuera', () => {
        const dates = ['2025-12-31', '2026-01-01'];
        const out = windowNav(dates, navOf(dates), 'YTD');
        expect(out.map((p) => p.date)).toEqual(['2026-01-01']);
    });

    it('Todo no recorta nada', () => {
        const dates = ['2020-01-01', '2026-01-01'];
        expect(windowNav(dates, navOf(dates), 'Todo')).toHaveLength(2);
    });

    it('la ventana se elige por fechas y solo despues se omiten los null', () => {
        // Un null en la frontera no empuja la ventana: primero se corta por
        // fecha y luego se omite el punto sin NAV.
        const dates = ['2026-01-01', '2026-01-02', '2026-01-31'];
        const out = windowNav(dates, [1, null, 3], '1M');
        expect(out).toEqual([pt('2026-01-31', 3)]);
    });
});

describe('logoSources: escape del ticker', () => {
    it('un caracter a escapar va codificado en todas las URLs', () => {
        const sources = logoSources('ABC#D');
        expect(sources).toEqual([
            'https://financialmodelingprep.com/image-stock/ABC%23D.png',
            '/api/logo/ABC%23D',
        ]);
        // Sin el escape (mutante) la URL llevaria el # crudo.
        expect(sources[0]).not.toContain('ABC#D');
        expect(sources[1]).not.toContain('ABC#D');
    });

    it('un espacio tambien se escapa y no genera variante .MC', () => {
        expect(logoSources('ABC DEF')).toEqual([
            'https://financialmodelingprep.com/image-stock/ABC%20DEF.png',
            '/api/logo/ABC%20DEF',
        ]);
    });
});

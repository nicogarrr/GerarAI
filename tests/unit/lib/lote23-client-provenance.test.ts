/**
 * Lote 23 de cobertura frontend: research/provenance-groups 91 % -> 100 %
 * (73/80 -> 80/80, medido con su suite propia en main) y research/client:
 * ya ~83 % (101/122, chunk research-nd con sus 93 importadores); este lote
 * pinea las ramas que faltaban: presupuestos de timeout por ruta,
 * requestSignal con y sin AbortSignal.any y jsonBody.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { jsonBody, RESEARCH_TIMEOUTS, researchTimeoutFor, requestSignal } from '@/lib/research/client';
import {
    periodEn, periodoEs, PROVENANCE_GROUPS, provenanceBasis, provenanceBasisEs, provenanceGroup,
} from '@/lib/research/provenance-groups';

describe('research/client: presupuestos de timeout por tipo de llamada', () => {
    it('un timeoutMs explicito valido manda (truncado); invalido o <= 0 se ignora', () => {
        expect(researchTimeoutFor('/api/cualquiera', 'GET', { timeoutMs: 12345.9 })).toBe(12345);
        expect(researchTimeoutFor('/api/cualquiera', 'GET', { timeoutMs: 0 })).toBe(RESEARCH_TIMEOUTS.GET_FAST_MS === 0 ? 0 : RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/cualquiera', 'GET', { timeoutMs: -5 })).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/cualquiera', 'GET', { timeoutMs: Number.NaN })).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
    });
    it('chat POST: 55 s; corrida de screener POST: 50 s; escaneo insider GET: 30 s', () => {
        expect(researchTimeoutFor('/api/chat', 'POST')).toBe(RESEARCH_TIMEOUTS.CHAT_MS);
        expect(RESEARCH_TIMEOUTS.CHAT_MS).toBe(55_000);
        expect(researchTimeoutFor('/api/screeners/run', 'POST')).toBe(RESEARCH_TIMEOUTS.SCREENER_RUN_MS);
        expect(researchTimeoutFor('/api/screeners/screens/7/run', 'POST')).toBe(RESEARCH_TIMEOUTS.SCREENER_RUN_MS);
        expect(RESEARCH_TIMEOUTS.SCREENER_RUN_MS).toBe(50_000);
        expect(researchTimeoutFor('/api/insider/signals/X', 'GET')).toBe(RESEARCH_TIMEOUTS.INSIDER_SCAN_MS);
        expect(RESEARCH_TIMEOUTS.INSIDER_SCAN_MS).toBe(30_000);
    });
    it('GET con fast o rutas de home/cartera: 8 s; el resto: 15 s global', () => {
        expect(researchTimeoutFor('/api/cualquiera', 'GET', { fast: true })).toBe(8_000);
        for (const path of ['/api/portfolio/x', '/api/portfolio/summary', '/api/portfolio/positions',
            '/api/watchlist', '/api/market/indices', '/api/market/movers']) {
            expect(researchTimeoutFor(path, 'GET')).toBe(8_000);
        }
        expect(researchTimeoutFor('/api/cualquiera', 'GET')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(researchTimeoutFor('/api/portfolio/x', 'POST')).toBe(RESEARCH_TIMEOUTS.GLOBAL_MS);
        expect(RESEARCH_TIMEOUTS.GLOBAL_MS).toBe(15_000);
    });
    it('requestSignal: sin caller es solo el presupuesto; con caller se respetan ambos', () => {
        const solo = requestSignal(null, 5_000);
        expect(solo.aborted).toBe(false);
        const caller = new AbortController();
        const ambas = requestSignal(caller.signal, 60_000);
        caller.abort('motivo');
        expect(ambas.aborted).toBe(true);
        expect(ambas.reason).toBe('motivo');
    });
    it('requestSignal sin AbortSignal.any (fallback): tambien combina caller y presupuesto', () => {
        const original = AbortSignal.any;
        // @ts-expect-error forzamos el fallback
        AbortSignal.any = undefined;
        try {
            const caller = new AbortController();
            const ambas = requestSignal(caller.signal, 60_000);
            expect(ambas.aborted).toBe(false);
            caller.abort('por el caller');
            expect(ambas.aborted).toBe(true);
            expect(ambas.reason).toBe('por el caller');
            // Caller ya abortado de entrada.
            const ya = new AbortController();
            ya.abort('de entrada');
            expect(requestSignal(ya.signal, 60_000).reason).toBe('de entrada');
        } finally {
            AbortSignal.any = original;
        }
    });
    it('jsonBody es JSON.stringify', () => {
        expect(jsonBody({ a: 1 })).toBe('{"a":1}');
    });
});

describe('research/provenance-groups: grupos y base de la cifra en ES y EN', () => {
    it('los cuatro grupos, en orden, con su titulo', () => {
        expect(PROVENANCE_GROUPS.map((g) => [g.key, g.title])).toEqual([
            ['reportado', 'Reportado'],
            ['sin_verificar', 'Reportado, fuente sin verificar'],
            ['calculado', 'Calculado de reportados'],
            ['supuesto', 'Supuestos del modelo'],
        ]);
    });
    it('dato=cifra reportada (verificada o no), derivado=calculado, el resto=supuesto', () => {
        expect(provenanceGroup('dato')).toBe('reportado');
        expect(provenanceGroup('dato', false)).toBe('sin_verificar');
        expect(provenanceGroup('derivado')).toBe('calculado');
        expect(provenanceGroup('derivado', false)).toBe('calculado');
        expect(provenanceGroup('politica')).toBe('supuesto');
        expect(provenanceGroup(null)).toBe('supuesto');
        expect(provenanceGroup(undefined)).toBe('supuesto');
    });
    it('periodoEs: «2025-09-27:FY» en español natural, ni ISO ni sufijo crudo', () => {
        expect(periodoEs('2025-09-27:FY')).toBe('ejercicio fiscal 2025 (cierre 27 sept 2025)');
        expect(periodoEs('2025-09-27:TTM')).toBe('últimos doce meses a 27 sept 2025');
        expect(periodoEs('2025-09-27:Q3')).toBe('T3 2025 (cierre 27 sept 2025)');
        expect(periodoEs('2025-09-27:H1')).toBe('H1 2025 (cierre 27 sept 2025)');
        expect(periodoEs('no-es-periodo')).toBe('no-es-periodo');
        expect(periodoEs('  2025-09-27:FY  ')).toBe('ejercicio fiscal 2025 (cierre 27 sept 2025)');
    });
    it('periodEn: el mismo criterio en inglés', () => {
        expect(periodEn('2025-09-27:FY')).toBe('fiscal year 2025 (ended Sep 27, 2025)');
        expect(periodEn('2025-09-27:TTM')).toBe('trailing twelve months to Sep 27, 2025');
        expect(periodEn('2025-09-27:Q3')).toBe('Q3 2025 (ended Sep 27, 2025)');
        expect(periodEn('2025-09-27:H2')).toBe('H2 2025 (ended Sep 27, 2025)');
        expect(periodEn('x')).toBe('x');
    });
    it('provenanceBasisEs: quita «dado», traduce bases conocidas y humaniza claves', () => {
        expect(provenanceBasisEs(null)).toBeNull();
        expect(provenanceBasisEs('   ')).toBeNull();
        expect(provenanceBasisEs('dado algo reportado')).toBe('Reportado');
        expect(provenanceBasisEs('Median of latest annual FCF margins'))
            .toBe('Mediana de los últimos márgenes FCF anuales');
        expect(provenanceBasisEs('annual revenue CAGR across available history'))
            .toBe('CAGR anual de ingresos en el historial disponible');
        expect(provenanceBasisEs('diluted share count CAGR across available history'))
            .toBe('CAGR de las acciones diluidas en el historial disponible');
        expect(provenanceBasisEs('diluted share count CAGR')).toBe('CAGR de las acciones diluidas');
        // snake_case crudo nunca se pinta: se humaniza.
        expect(provenanceBasisEs('mediana de las últimas 3 observaciones anuales de free_cash_flow'))
            .toBe('Mediana de las últimas 3 observaciones anuales de flujo de caja libre');
        expect(provenanceBasisEs('mediana de la última observación anual de free_cash_flow'))
            .toBe('Mediana de la última observación anual de flujo de caja libre');
        expect(provenanceBasisEs('mediana de las últimas 1 observaciones anuales de free_cash_flow'))
            .toBe('Mediana de la última observación anual de flujo de caja libre');
        expect(provenanceBasisEs('mediana de las últimas 0 observaciones anuales de free_cash_flow'))
            .toBe('Sin observaciones anuales de flujo de caja libre');
        expect(provenanceBasisEs('sin observaciones anuales de net_debt'))
            .toBe('Sin observaciones anuales de deuda neta');
        expect(provenanceBasisEs('x reportado (periodo 2025-09-27:FY)'))
            .toBe('Reportado, ejercicio fiscal 2025 (cierre 27 sept 2025)');
        expect(provenanceBasisEs('texto libre cualquiera')).toBe('Texto libre cualquiera');
    });
    it('provenanceBasis: locale en traduce los mismos patrones al inglés', () => {
        expect(provenanceBasis(null, 'en')).toBeNull();
        expect(provenanceBasis('given algo reportado', 'en')).toBe('Reported');
        expect(provenanceBasis('x reportado (periodo 2025-09-27:Q3)', 'en'))
            .toBe('Reported, Q3 2025 (ended Sep 27, 2025)');
        expect(provenanceBasis('mediana de las últimas 2 observaciones anuales de market_cap', 'en'))
            .toBe('Median of the latest 2 annual observations of market capitalization');
        expect(provenanceBasis('mediana de la última observación anual de roce', 'en'))
            .toBe('Median of the latest annual observation of return on capital employed (ROCE)');
        expect(provenanceBasis('mediana de las últimas 1 observaciones anuales de roce', 'en'))
            .toBe('Median of the latest annual observation of return on capital employed (ROCE)');
        expect(provenanceBasis('mediana de las últimas 0 observaciones anuales de roce', 'en'))
            .toBe('No annual observations of return on capital employed (ROCE)');
        expect(provenanceBasis('sin observaciones anuales de free_cash_flow', 'en'))
            .toBe('No annual observations of free cash flow');
        expect(provenanceBasis('texto libre', 'en')).toBe('Texto libre');
        // Locale distinto de 'en' cae al español.
        expect(provenanceBasis('x reportado', 'es')).toBe('Reportado');
    });
});

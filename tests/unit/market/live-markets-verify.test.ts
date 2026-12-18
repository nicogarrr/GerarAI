// @vitest-environment node
import { describe, expect, it } from 'vitest';

import {
    buildVerifyRow,
    formatVerifyRow,
    summarizeVerifyRows,
    verificationPassed,
    type VerifyRow,
} from '@/lib/market/live-markets-verify';
import type { LiveQuoteSpec } from '@/lib/market/live-quotes';

const SPEC: LiveQuoteSpec = { symbol: 'ES=F', nameKey: 'esf', kind: 'futuro', unit: 'index', decimals: 2 };
const NY = 'America/New_York';
// Barras jueves/viernes y cotización del viernes 21:00 UTC (mismo día de mercado).
const D1 = Date.UTC(2026, 10, 12, 21, 0) / 1000;
const D2 = Date.UTC(2026, 10, 13, 21, 0) / 1000;
const NOW_MS = (D2 + 3600) * 1000;

interface ChartPayload {
    chart: {
        result: {
            meta: Record<string, unknown>;
            timestamp?: (number | null)[];
            indicators?: { quote: { close?: (number | null)[] }[] };
        }[];
        error: unknown;
    };
}

const payloadOk: ChartPayload = {
    chart: {
        result: [{
            meta: {
                regularMarketPrice: 7583,
                regularMarketTime: D2,
                currency: 'USD',
                exchangeName: 'CME',
                instrumentType: 'FUTURE',
                exchangeTimezoneName: NY,
            },
            timestamp: [D1, D2],
            indicators: { quote: [{ close: [7544.25, 7583] }] },
        }],
        error: null,
    },
};

describe('buildVerifyRow', () => {
    it('fila OK: precio, antigüedad medida, identidad del proveedor y cambio con referencia', () => {
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload: payloadOk }, NOW_MS);
        expect(row.status).toBe('ok');
        expect(row.price).toBe(7583);
        expect(row.ageSeconds).toBe(3600);
        expect(row.exchangeName).toBe('CME');
        expect(row.instrumentType).toBe('FUTURE');
        expect(row.currency).toBe('USD');
        expect(row.bars).toBe(2);
        expect(row.changeComputable).toBe(true);
        expect(row.symbol).toBe('ES=F');
        expect(row.kind).toBe('futuro');
    });

    it('no informa de una cotización futura como instantánea', () => {
        const payload = structuredClone(payloadOk);
        Object.assign(payload.chart.result[0]!.meta, {
            postMarketPrice: 9000,
            postMarketTime: NOW_MS / 1000 + 1,
        });
        expect(buildVerifyRow(SPEC, { httpStatus: 200, payload }, NOW_MS)).toMatchObject({
            price: 7583, ageSeconds: 3600, changeComputable: true,
        });
    });

    it('una sola barra el día de la cotización: precio OK pero cambio sin referencia (N/D)', () => {
        const payload = structuredClone(payloadOk);
        payload.chart.result[0]!.timestamp = [D2];
        payload.chart.result[0]!.indicators!.quote[0]!.close = [7583];
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload }, NOW_MS);
        expect(row.status).toBe('ok');
        expect(row.bars).toBe(1);
        expect(row.changeComputable).toBe(false);
    });

    it('sin precio utilizable: sin_precio (la UI pintaría N/D)', () => {
        const payload = { chart: { result: [{ meta: { regularMarketPrice: null } }], error: null } };
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload }, NOW_MS);
        expect(row.status).toBe('sin_precio');
        expect(row.price).toBeNull();
        expect(row.ageSeconds).toBeNull();
    });

    it('fallo de red/timeout (httpStatus null) y HTTP no-2xx: error_http', () => {
        expect(buildVerifyRow(SPEC, { httpStatus: null, payload: null }, NOW_MS).status).toBe('error_http');
        expect(buildVerifyRow(SPEC, { httpStatus: 429, payload: null }, NOW_MS).status).toBe('error_http');
        expect(buildVerifyRow(SPEC, { httpStatus: 500, payload: payloadOk }, NOW_MS).status).toBe('error_http');
    });

    it('payload sin forma chart.result[0] o con chart.error: payload_roto', () => {
        expect(buildVerifyRow(SPEC, { httpStatus: 200, payload: null }, NOW_MS).status).toBe('payload_roto');
        expect(buildVerifyRow(SPEC, { httpStatus: 200, payload: 'texto' }, NOW_MS).status).toBe('payload_roto');
        expect(buildVerifyRow(SPEC, { httpStatus: 200, payload: { chart: { result: [], error: null } } }, NOW_MS).status).toBe('payload_roto');
        expect(buildVerifyRow(SPEC, { httpStatus: 200, payload: { chart: { result: null, error: { code: 'Not Found' } } } }, NOW_MS).status).toBe('payload_roto');
    });

    it('barras con cierre null/0 no cuentan como referencia válida', () => {
        const payload = structuredClone(payloadOk);
        payload.chart.result[0]!.indicators!.quote[0]!.close = [null, 7583];
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload }, NOW_MS);
        expect(row.bars).toBe(1);
        expect(row.changeComputable).toBe(false);
    });
});

describe('summarizeVerifyRows / verificationPassed', () => {
    const okRow = buildVerifyRow(SPEC, { httpStatus: 200, payload: payloadOk }, NOW_MS);
    const okSinRef: VerifyRow = { ...okRow, changeComputable: false };
    const sinPrecio = buildVerifyRow(SPEC, { httpStatus: 200, payload: { chart: { result: [{ meta: {} }], error: null } } }, NOW_MS);
    const errorHttp = buildVerifyRow(SPEC, { httpStatus: null, payload: null }, NOW_MS);
    const roto = buildVerifyRow(SPEC, { httpStatus: 200, payload: 42 }, NOW_MS);

    it('cuenta por estado y conserva la mayor antigüedad medida', () => {
        const summary = summarizeVerifyRows([okRow, okSinRef, sinPrecio, errorHttp, roto]);
        expect(summary).toEqual({
            total: 5,
            ok: 2,
            sinPrecio: 1,
            errorHttp: 1,
            payloadRoto: 1,
            sinReferencia: 1,
            maxAgeSeconds: 3600,
            maxAgeSymbol: 'ES=F',
            byGroup: {
                futuro: { total: 5, ok: 2, sinReferencia: 1, maxAgeSeconds: 3600, maxAgeSymbol: 'ES=F' },
            },
        });
    });

    it('desglosa por grupo: cada kind acumula sus totales y su antigüedad máxima', () => {
        const indiceRow: VerifyRow = { ...okRow, symbol: '^X', name: 'X', kind: 'indice', ageSeconds: 120 };
        const summary = summarizeVerifyRows([okRow, indiceRow, errorHttp]);
        expect(summary.byGroup.futuro).toEqual({ total: 2, ok: 1, sinReferencia: 0, maxAgeSeconds: 3600, maxAgeSymbol: 'ES=F' });
        expect(summary.byGroup.indice).toEqual({ total: 1, ok: 1, sinReferencia: 0, maxAgeSeconds: 120, maxAgeSymbol: '^X' });
    });

    it('la antigüedad máxima por grupo compara de verdad dentro del mismo grupo', () => {
        // Dos filas OK del MISMO kind con edades distintas, en ambos ordenes:
        // invertir la comparacion pintaria la minima como maxima (mutante G4).
        const baja: VerifyRow = { ...okRow, ageSeconds: 120 };
        const alta: VerifyRow = { ...okRow, ageSeconds: 3600 };
        expect(summarizeVerifyRows([baja, alta]).byGroup.futuro?.maxAgeSeconds).toBe(3600);
        expect(summarizeVerifyRows([alta, baja]).byGroup.futuro?.maxAgeSeconds).toBe(3600);
        // Edad 0: sin la guarda === null la comparacion contra null es falsa
        // y el maximo quedaria null (mutante G5). 0 s es una medida legitima.
        const cero: VerifyRow = { ...okRow, ageSeconds: 0 };
        expect(summarizeVerifyRows([cero]).byGroup.futuro?.maxAgeSeconds).toBe(0);
    });

    it('nombra el símbolo que marca la antigüedad máxima, por grupo y global', () => {
        // Encontrar al culpable de un max alto sin este nombre exigia un probe
        // aparte (caso EURBRL=X, 10-dic ~03:42 CET). El nombre tiene que ser
        // el de la fila MAS antigua, no el de la ultima ni el de la primera.
        const vieja: VerifyRow = { ...okRow, symbol: 'OLD=F', ageSeconds: 3600 };
        const nueva: VerifyRow = { ...okRow, symbol: 'NEW=F', ageSeconds: 120 };
        const s1 = summarizeVerifyRows([vieja, nueva]);
        expect(s1.byGroup.futuro?.maxAgeSymbol).toBe('OLD=F');
        expect(s1.maxAgeSymbol).toBe('OLD=F');
        const s2 = summarizeVerifyRows([nueva, vieja]);
        expect(s2.byGroup.futuro?.maxAgeSymbol).toBe('OLD=F');
        expect(s2.maxAgeSymbol).toBe('OLD=F');
        // Sin filas OK con hora: null (edad N/D), nunca un nombre inventado.
        const sinHora: VerifyRow = { ...okRow, ageSeconds: null };
        expect(summarizeVerifyRows([sinHora]).byGroup.futuro?.maxAgeSymbol).toBeNull();
    });

    it('la antigüedad máxima GLOBAL compara de verdad entre filas OK (residual del auditor)', () => {
        // Mismo pin que el del grupo pero a nivel summary.maxAgeSeconds:
        // invertir la comparacion global dejaba 15/15 en verde (10-dic-2026).
        const baja: VerifyRow = { ...okRow, ageSeconds: 120 };
        const alta: VerifyRow = { ...okRow, ageSeconds: 3600 };
        expect(summarizeVerifyRows([baja, alta]).maxAgeSeconds).toBe(3600);
        expect(summarizeVerifyRows([alta, baja]).maxAgeSeconds).toBe(3600);
        const cero: VerifyRow = { ...okRow, ageSeconds: 0 };
        expect(summarizeVerifyRows([cero]).maxAgeSeconds).toBe(0);
    });

    it('sin filas OK con hora: antigüedad máxima null', () => {
        expect(summarizeVerifyRows([errorHttp]).maxAgeSeconds).toBeNull();
    });

    it('el veredicto exige TODOS los símbolos del catálogo con precio utilizable', () => {
        expect(verificationPassed([okRow, okSinRef])).toBe(true);
        expect(verificationPassed([okRow, sinPrecio])).toBe(false);
        expect(verificationPassed([errorHttp])).toBe(false);
        expect(verificationPassed([])).toBe(true);
    });
});

describe('formatVerifyRow', () => {
    it('fila OK: símbolo, precio, antigüedad legible, identidad y barras', () => {
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload: payloadOk }, NOW_MS);
        const line = formatVerifyRow(row);
        expect(line).toContain('ES=F');
        expect(line).toContain('OK');
        expect(line).toContain('price=7583');
        expect(line).toContain('age=hace 1 h');
        expect(line).toContain('CME/FUTURE');
        expect(line).toContain('bars=2');
        expect(line).not.toContain('change=N/D');
    });

    it('marca el cambio N/D cuando no hay referencia y la antigüedad N/D sin hora', () => {
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload: payloadOk }, NOW_MS);
        const line = formatVerifyRow({ ...row, changeComputable: false, ageSeconds: null });
        expect(line).toContain('change=N/D');
        expect(line).toContain('age=N/D');
    });

    it('fila fallida: solo símbolo y estado, sin columnas inventadas', () => {
        const line = formatVerifyRow(buildVerifyRow(SPEC, { httpStatus: null, payload: null }, NOW_MS));
        expect(line).toContain('HTTP_ERROR');
        expect(line).not.toContain('price=');
        expect(line).not.toContain('bars=');
    });

    it('locale en: antigüedad en inglés', () => {
        const row = buildVerifyRow(SPEC, { httpStatus: 200, payload: payloadOk }, NOW_MS);
        expect(formatVerifyRow(row, 'en')).toContain('age=1 h ago');
    });
});

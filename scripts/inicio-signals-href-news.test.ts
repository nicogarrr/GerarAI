/**
 * Inicio (frente C): señales no disponibles por plazo cliente corto,
 * URL de ficha doble codificada y etiqueta de carga de noticias genérica.
 * Ejecución: node --experimental-strip-types --test scripts/inicio-signals-href-news.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { encodedTickerSegment, researchHref } from '../lib/research/research-href.ts';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { fetchHoldingSignals, HOLDING_SIGNALS_TIMEOUT_MS } from '../lib/portfolio/holding-signals-fetch.ts';

describe('enlace a ficha: codificado una sola vez', () => {
    it('ticker normal y con punto no cambian', () => {
        assert.equal(researchHref('AAPL'), '/research/AAPL');
        assert.equal(researchHref('BRK.B'), '/research/BRK.B');
        assert.equal(researchHref('SAN.MC', '?view=tesis'), '/research/SAN.MC?view=tesis');
    });

    it('crudo, codificado y doble codificado dan la misma URL', () => {
        assert.equal(researchHref('BRK/B'), '/research/BRK%2FB');
        assert.equal(researchHref('BRK%2FB'), '/research/BRK%2FB');
        assert.equal(researchHref('BRK%252FB'), '/research/BRK%2FB');
        assert.equal(researchHref('^GSPC'), '/research/%5EGSPC');
        assert.equal(researchHref('%5EGSPC'), '/research/%5EGSPC');
        assert.equal(researchHref('%255EGSPC'), '/research/%5EGSPC');
    });

    it('es idempotente y conserva query/ancla del llamante', () => {
        const once = researchHref('BRK/B', '?view=fuentes#cambios');
        assert.equal(once, '/research/BRK%2FB?view=fuentes#cambios');
        assert.equal(encodedTickerSegment(encodedTickerSegment('BRK/B')), 'BRK%2FB');
    });

    it('un % suelto no rompe: se codifica como parte del símbolo', () => {
        assert.equal(researchHref('100%'), '/research/100%25');
    });
});

describe('señales de posiciones: plazo y forma', () => {
    it('el plazo cliente cubre el presupuesto del servidor (DCA 30 s), no los 8 s de sección', () => {
        assert.ok(HOLDING_SIGNALS_TIMEOUT_MS > 30_000, `plazo ${HOLDING_SIGNALS_TIMEOUT_MS} ms`);
    });

    it('pide símbolos normalizados una vez y devuelve los datos', async () => {
        const original = globalThis.fetch;
        let seenUrl = '';
        let seenSignal: AbortSignal | undefined;
        globalThis.fetch = (async (url: string, init: RequestInit) => {
            seenUrl = url;
            seenSignal = init.signal ?? undefined;
            return {
                ok: true,
                json: async () => ({
                    data: { fairValues: {}, dca: null, fairValuesFailed: false, dcaFailed: false },
                    error: null,
                }),
            };
        }) as typeof fetch;
        try {
            const out = await fetchHoldingSignals([' uber ', 'UBER', 'BRK.B']);
            assert.equal(out.fairValuesFailed, false);
            assert.equal(seenUrl, '/api/home/holding-signals?symbols=UBER%2CBRK.B');
            assert.ok(seenSignal && !seenSignal.aborted);
        } finally {
            globalThis.fetch = original;
        }
    });

    it('un cuerpo sin data lanza (fallo declarado), no devuelve undefined al hook', async () => {
        const original = globalThis.fetch;
        globalThis.fetch = (async () => ({
            ok: true,
            json: async () => ({ error: null }),
        })) as unknown as typeof fetch;
        try {
            await assert.rejects(() => fetchHoldingSignals(['UBER']), /holding_signals_malformed/);
        } finally {
            globalThis.fetch = original;
        }
    });
});

describe('etiqueta de carga de noticias', () => {
    it('el esqueleto anuncia «Cargando noticias…», no el genérico', () => {
        const source = readFileSync(new URL('../components/LoadingState.tsx', import.meta.url), 'utf8');
        const newsSkeleton = source.slice(source.indexOf('NewsLoadingSkeleton'), source.indexOf('StockCardSkeleton'));
        assert.match(newsSkeleton, /home\.news\.loading/);
        assert.doesNotMatch(newsSkeleton, /common\.states\.loading/);
        for (const [lang, label] of [['es', 'Cargando noticias…'], ['en', 'Loading news…']] as const) {
            const messages = JSON.parse(
                readFileSync(new URL(`../lib/i18n/messages/${lang}/home.json`, import.meta.url), 'utf8'),
            ) as { news: { loading?: string } };
            assert.equal(messages.news.loading, label);
        }
    });
});

/**
 * Lote 3 de cobertura frontend: utilidades de knowledge, taxes, portfolio y
 * ui que ningun test importaba (cobertura 0 % medida en la suite vitest).
 * Fija: feedback de jobs de extraccion (un resultado ausente no es cero),
 * textos de biblioteca traducidos solo si coinciden con el catalogo ES,
 * normalizacion del campo ticker, columnas monetarias fiscales con coste
 * desconocido como N/D, informe fiscal por ejercicio, ausencia de
 * puntuacion no es 0, validacion estricta de canales de YouTube y la serie
 * de historico de cartera verificada (sin puentear retornos que faltan).
 */
import { describe, expect, it } from 'vitest';

import { extractionFailureText, extractionResultText, hasDefaultCollections, noPrinciplesText } from '@/lib/knowledge/job-feedback';
import { libraryText } from '@/lib/knowledge/library-text';
import { knowledgeTickerFormValue, libraryReadingsPath, libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import { formatHoldingMoney, formatHoldingCell } from '@/lib/taxes/holding-money';
import { reportForYear } from '@/lib/taxes/report-state';
import { portfolioScoreDisplay } from '@/lib/portfolio-score-display';
import { isYouTubeVideoId, isYouTubeChannelUrl, isVideoTimestamp, validInvestorVideos } from '@/lib/ui/youtube-video';
import { verifiedPortfolioHistory, qualifiedHistoricalMetrics } from '@/lib/portfolio-history';
import { formatMoney, naFor } from '@/lib/format';
import { translateMessage } from '@/lib/i18n/translate';
import type { TranslateFn } from '@/lib/i18n/translate';

const t: TranslateFn = ((key: string, vars?: Record<string, unknown>) =>
    vars ? `${key}(${JSON.stringify(vars)})` : key) as unknown as TranslateFn;

describe('knowledge/job-feedback', () => {
    it('el diagnostico del proveedor nunca sale: timeout, cuota y generico', () => {
        expect(extractionFailureText('Connection timed out after 30s', t)).toBe('knowledge.jobFeedback.timeout');
        expect(extractionFailureText('HTTP 429 quota exceeded', t)).toBe('knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('rate limit reached', t)).toBe('knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('boom', t)).toBe('knowledge.jobFeedback.failed');
        expect(extractionFailureText(null, t)).toBe('knowledge.jobFeedback.failed');
    });

    it('resultado: ausente no es cero; solo ids grabados cuentan', () => {
        expect(extractionResultText(undefined, t)).toBeNull();
        expect(extractionResultText({ status: 'running', result: {}, error: null }, t)).toBeNull();
        expect(extractionResultText({ status: 'failed', result: {}, error: 'timeout' }, t)).toBe('knowledge.jobFeedback.timeout');
        const completed = extractionResultText({ status: 'completed', result: { principle_ids: [1, 2, 3] }, error: null }, t);
        expect(completed).toContain('knowledge.jobFeedback.completed');
        expect(completed).toContain('principlesFound');
        const one = extractionResultText({ status: 'completed', result: { principle_ids: [7] }, error: null }, t);
        expect(one).toContain('principlesFoundOne');
        const partial = extractionResultText({ status: 'partial', result: { principle_ids: [] }, error: null }, t);
        expect(partial).toContain('knowledge.jobFeedback.partial');
        const noIds = extractionResultText({ status: 'completed', result: {}, error: null }, t);
        expect(noIds).toContain('countUnavailable');
    });

    it('empty-state distingue nunca extraido, vacio completado, parcial y fallido', () => {
        expect(noPrinciplesText([], t)).toBe('knowledge.jobFeedback.noPrinciples');
        expect(noPrinciplesText([{ status: 'running', result: {}, error: null }], t)).toBe('knowledge.jobFeedback.noPrinciples');
        expect(noPrinciplesText([{ status: 'failed', result: {}, error: '429' }], t)).toBe('knowledge.jobFeedback.unavailable');
        expect(noPrinciplesText([{ status: 'completed', result: { principle_ids: [] }, error: null }], t)).toBe('knowledge.jobFeedback.completedEmpty');
        expect(noPrinciplesText([{ status: 'partial', result: { principle_ids: [] }, error: null }], t)).toBe('knowledge.jobFeedback.partialEmpty');
        expect(noPrinciplesText([{ status: 'partial', result: {}, error: null }], t)).toBe('knowledge.jobFeedback.partialEmpty');
        expect(noPrinciplesText([{ status: 'completed', result: { principle_ids: [1] }, error: null }], t)).toBe('knowledge.jobFeedback.noPrinciples');
    });

    it('hasDefaultCollections exige las diez colecciones', () => {
        const names = ['Buffett & Munger', 'Howard Marks', 'Fundsmith', 'Numantia', 'Capital Allocation', 'Cyclicals', 'Compounders', 'Pre-revenue', 'Space Industry', 'Personal Mistakes'];
        expect(hasDefaultCollections(names.map((name) => ({ name })))).toBe(true);
        expect(hasDefaultCollections(names.slice(1).map((name) => ({ name })))).toBe(false);
        expect(hasDefaultCollections([])).toBe(false);
    });
});

describe('knowledge/library-text', () => {
    it('traduce solo si el texto coincide con el catalogo ES; si no, pasa tal cual', () => {
        const es = translateMessage('es', 'brain.library.disclaimer');
        expect(libraryText(es, t)).toBe('brain.library.disclaimer');
        expect(libraryText('Un aviso que no existe', t)).toBe('Un aviso que no existe');
    });
});

describe('knowledge/document-ticker', () => {
    it('campo ticker: strip + mayusculas; vacio o no string quita el ticker', () => {
        expect(knowledgeTickerFormValue(' asts ')).toBe('ASTS');
        expect(knowledgeTickerFormValue('')).toBeNull();
        expect(knowledgeTickerFormValue('   ')).toBeNull();
        expect(knowledgeTickerFormValue(null)).toBeNull();
        expect(knowledgeTickerFormValue(new File(['x'], 'x.txt'))).toBeNull();
    });

    it('rutas de la biblioteca codificadas', () => {
        expect(libraryReadingsPath('BRK-B')).toBe('/api/knowledge/documents?ticker=BRK-B&status=ready&limit=50');
        expect(libraryDocumentHref(42)).toBe('/knowledge?document=42');
    });
});

describe('taxes/holding-money', () => {
    it('importe ausente es N/D; divisa invalida cae a EUR', () => {
        expect(formatHoldingMoney(null, 'USD')).toBe(naFor('es'));
        expect(formatHoldingMoney(undefined, 'USD')).toBe(naFor('es'));
        expect(formatHoldingMoney('', 'USD')).toBe(naFor('es'));
        expect(formatHoldingMoney(100, 'USD')).toBe(formatMoney(100, 'USD', undefined, undefined, 'es'));
        expect(formatHoldingMoney(100, 'XX')).toBe(formatMoney(100, 'EUR', undefined, undefined, 'es'));
        expect(formatHoldingMoney(100, null)).toBe(formatMoney(100, 'EUR', undefined, undefined, 'es'));
    });

    it('cantidad > 0 con coste 0 o ausente: base y plusvalia N/D, valor de mercado no', () => {
        const record = { quantity: 10, cost_basis: 0, currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', 0, record)).toBe(naFor('es'));
        expect(formatHoldingCell('unrealized_pnl', 5, record)).toBe(naFor('es'));
        expect(formatHoldingCell('market_value', 100, record)).toBe(formatMoney(100, 'EUR', undefined, undefined, 'es'));
        const noCost = { quantity: 10, cost_basis: null, currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', null, noCost)).toBe(naFor('es'));
        const badCost = { quantity: 10, cost_basis: 'abc', currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', 'abc', badCost)).toBe(naFor('es'));
        // Coste 0 con cantidad 0 SI es un dato: se pinta.
        const zeroZero = { quantity: 0, cost_basis: 0, currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', 0, zeroZero)).toBe(formatMoney(0, 'EUR', undefined, undefined, 'es'));
        // Coste real conocido: se pinta.
        const known = { quantity: 10, cost_basis: 42.5, currency: 'EUR' };
        expect(formatHoldingCell('cost_basis', 42.5, known)).toBe(formatMoney(42.5, 'EUR', undefined, undefined, 'es'));
    });
});

describe('taxes/report-state', () => {
    it('el override solo aplica a su ejercicio; si no, manda el informe del servidor', () => {
        const server = { from: 'server' } as never;
        const local = { from: 'local' } as never;
        expect(reportForYear(null, server, 2026)).toBe(server);
        expect(reportForYear({ year: 2026, report: local }, server, 2026)).toBe(local);
        expect(reportForYear({ year: 2025, report: local }, server, 2026)).toBe(server);
        expect(reportForYear({ year: 2026, report: null }, server, 2026)).toBeNull();
    });
});

describe('portfolio-score-display', () => {
    it('ausente no es cero: null es no-data, 0 es una medicion', () => {
        expect(portfolioScoreDisplay(null)).toEqual({ kind: 'no-data' });
        expect(portfolioScoreDisplay(0)).toEqual({ kind: 'score', value: 0, isPercent: false });
        expect(portfolioScoreDisplay(87.3, true)).toEqual({ kind: 'score', value: 87.3, isPercent: true });
    });
});

describe('ui/youtube-video', () => {
    it('video id de YouTube: exactamente 11 caracteres del alfabeto', () => {
        expect(isYouTubeVideoId('dQw4w9WgXcQ')).toBe(true);
        expect(isYouTubeVideoId('dQw4w9WgXc')).toBe(false);
        expect(isYouTubeVideoId('dQw4w9WgXcQQ')).toBe(false);
        expect(isYouTubeVideoId('dQw4w9WgXc!')).toBe(false);
        expect(isYouTubeVideoId(12345678901)).toBe(false);
        expect(isYouTubeVideoId(null)).toBe(false);
    });

    it('canal: solo HTTPS youtube.com sin credenciales, puerto ni query', () => {
        expect(isYouTubeChannelUrl('https://www.youtube.com/@Numantia')).toBe(true);
        expect(isYouTubeChannelUrl('https://www.youtube.com/@Numantia/')).toBe(true);
        expect(isYouTubeChannelUrl('https://youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx')).toBe(true);
        expect(isYouTubeChannelUrl('http://www.youtube.com/@Numantia')).toBe(false);
        expect(isYouTubeChannelUrl('https://evil.com/@Numantia')).toBe(false);
        expect(isYouTubeChannelUrl('https://user:pass@www.youtube.com/@Numantia')).toBe(false);
        expect(isYouTubeChannelUrl('https://www.youtube.com:8443/@Numantia')).toBe(false);
        expect(isYouTubeChannelUrl('https://www.youtube.com/@Numantia?x=1')).toBe(false);
        expect(isYouTubeChannelUrl('https://www.youtube.com/channel/UCcorta')).toBe(false);
        expect(isYouTubeChannelUrl('no es una url')).toBe(false);
        expect(isYouTubeChannelUrl(42)).toBe(false);
    });

    it('timestamp: ISO con zona explicita y dia real (29-feb solo en bisiesto)', () => {
        expect(isVideoTimestamp('2026-01-15T10:30:00Z')).toBe(true);
        expect(isVideoTimestamp('2026-01-15T10:30:00.123+02:00')).toBe(true);
        expect(isVideoTimestamp('2024-02-29T00:00:00Z')).toBe(true);
        expect(isVideoTimestamp('2026-02-29T00:00:00Z')).toBe(false);
        expect(isVideoTimestamp('2026-13-01T00:00:00Z')).toBe(false);
        expect(isVideoTimestamp('2026-01-32T00:00:00Z')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T25:00:00Z')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T10:61:00Z')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T10:30:61Z')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T10:30:00')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T10:30:00+24:00')).toBe(false);
        expect(isVideoTimestamp('2026-01-15T10:30:00+02:99')).toBe(false);
        expect(isVideoTimestamp('hace un rato')).toBe(false);
        expect(isVideoTimestamp(1700000000)).toBe(false);
    });

    it('validInvestorVideos: filtra lo invalido, dedup por id, ordena por fecha y capa en 6', () => {
        const video = (id: string, date: string) => ({
            video_id: id,
            title: 'Tesis',
            published_at: date,
            channel_name: 'Canal',
            channel_url: 'https://www.youtube.com/@Canal',
            channel_kind: 'personal_confirmed',
        });
        expect(validInvestorVideos(null)).toEqual([]);
        expect(validInvestorVideos('x')).toEqual([]);
        const valid = [
            video('AAAAAAAAAAA', '2026-01-01T10:00:00Z'),
            video('BBBBBBBBBBB', '2026-01-03T10:00:00Z'),
            video('AAAAAAAAAAA', '2026-01-02T10:00:00Z'), // duplicado: fuera
            { ...video('CCCCCCCCCCC', '2026-01-04T10:00:00Z'), title: ' ' }, // sin titulo
            { ...video('DDDDDDDDDDD', '2026-01-05T10:00:00Z'), channel_url: 'https://evil.com/@Canal' },
            { ...video('EEEEEEEEEEE', 'no-fecha') },
            { ...video('FFFFFFFFFFF', '2026-01-06T10:00:00Z'), channel_kind: 'random' },
            'basura',
            null,
        ];
        const out = validInvestorVideos(valid);
        expect(out.map((v) => v.video_id)).toEqual(['BBBBBBBBBBB', 'AAAAAAAAAAA']);
        const siete = Array.from({ length: 7 }, (_, i) => video(`VIDEOS${String(i).padStart(5, '0')}`, `2026-01-0${i + 1}T10:00:00Z`));
        expect(validInvestorVideos(siete)).toHaveLength(6);
    });
});

describe('portfolio-history', () => {
    const row = (date: string, total: number, flow: number, daily: number | null, twr: number | null, extra: Record<string, unknown> = {}) => ({
        snapshot_date: date,
        base_currency: 'EUR',
        pricing_coverage: 1,
        total_value_base: total,
        net_external_flow_base: flow,
        daily_return: daily,
        cumulative_twr: twr,
        metadata: null,
        ...extra,
    }) as never;

    // Serie coherente: 100 -> 101 (+1 %) -> 113,02 (+2 % con aportacion de 10).
    const serie = [
        row('2026-01-01', 100, 0, 0, 0),
        row('2026-01-02', 101, 0, 0.01, 0.01),
        row('2026-01-03', 113.02, 10, 0.02, 0.0302),
    ];

    it('serie continua y coherente: fechas, NAV y TWR verificados', () => {
        const out = verifiedPortfolioHistory(serie, 'EUR');
        expect(out).toBeDefined();
        expect(out?.dates).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
        expect(out?.nav).toEqual([100, 101, 113.02]);
        expect(out?.daily_returns).toEqual([0, 0.01, 0.02]);
        expect(out?.twr).toBeCloseTo(0.0302, 12);
        expect(out?.start_date).toBe('2026-01-01');
        expect(out?.end_date).toBe('2026-01-03');
        expect(out?.rebuild_reset_date).toBeNull();
    });

    it('acepta filas desordenadas y las ordena', () => {
        const out = verifiedPortfolioHistory([serie[2], serie[0], serie[1]], 'EUR');
        expect(out?.dates).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
    });

    it('fecha duplicada anula la serie entera', () => {
        expect(verifiedPortfolioHistory([...serie, serie[1]], 'EUR')).toBeUndefined();
    });

    it('un retorno incoherente con los flujos reinicia la serie (no se puentea)', () => {
        const bad = [serie[0], serie[1], row('2026-01-03', 999, 0, 0.02, 0.0302)];
        expect(verifiedPortfolioHistory(bad, 'EUR')).toBeUndefined();
    });

    it('filas sin retorno, otra divisa o cobertura parcial quedan fuera', () => {
        const conHueco = [
            row('2025-12-31', 99, 0, null, null),
            ...serie,
        ];
        // La serie completa queda en 01-01..01-03, coherente desde la base.
        const out = verifiedPortfolioHistory(conHueco, 'EUR');
        expect(out?.dates).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
        expect(verifiedPortfolioHistory(serie, 'USD')).toBeUndefined();
        const parcial = serie.map((r) => ({ ...(r as object), pricing_coverage: 0.5 }) as never);
        expect(verifiedPortfolioHistory(parcial, 'EUR')).toBeUndefined();
    });

    it('menos de dos puntos validos no pintan grafico', () => {
        expect(verifiedPortfolioHistory([serie[0]], 'EUR')).toBeUndefined();
        expect(verifiedPortfolioHistory([], 'EUR')).toBeUndefined();
    });

    it('base de reconstruccion reinicia la serie y queda fechada', () => {
        const rebuilt = [
            row('2025-12-30', 50, 0, 0, 0),
            row('2025-12-31', 999, 0, 9.98, 9.98),
            row('2026-01-01', 100, 0, 0, 0, { metadata: { twr_base_after_scope_change: true } }),
            serie[1],
            serie[2],
        ];
        const out = verifiedPortfolioHistory(rebuilt, 'EUR');
        expect(out?.dates).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
        expect(out?.rebuild_reset_date).toBe('2026-01-01');
    });

    it('metricas solo si cuadran con la serie verificada', () => {
        const history = verifiedPortfolioHistory(serie, 'EUR');
        const cumulative = history!.daily_returns.reduce((wealth, r) => wealth * (1 + r), 1) - 1;
        const metrics = { n_observations: 3, cumulative_return: cumulative };
        expect(qualifiedHistoricalMetrics(serie, history, metrics)).toBe(metrics);
        expect(qualifiedHistoricalMetrics(serie, history, { n_observations: 2, cumulative_return: cumulative })).toBeNull();
        expect(qualifiedHistoricalMetrics(serie, history, { n_observations: 3, cumulative_return: 0.5 })).toBeNull();
        expect(qualifiedHistoricalMetrics(serie, history, { n_observations: 3, cumulative_return: null })).toBeNull();
        expect(qualifiedHistoricalMetrics(serie, history, null)).toBeNull();
        expect(qualifiedHistoricalMetrics(serie, undefined, metrics)).toBeNull();
        // Menos retornos grabados que la serie verificada: el tearsheet no la califica.
        expect(qualifiedHistoricalMetrics(serie.slice(0, 2), history, metrics)).toBeNull();
    });
});

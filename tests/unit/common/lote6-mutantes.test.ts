/**
 * Lote 6b: mutantes supervivientes detectados por el auditor sobre la PR
 * #7348 (lote 3). Cada test mata un mutante concreto: coste ausente o NaN
 * y divisa en minusculas en holding-money; reset, hueco y tolerancia 1e-7
 * en portfolio-history; username/password por separado y ano de siglo en
 * youtube-video; la palabra «quota» sola en job-feedback.
 */
import { describe, expect, it } from 'vitest';

import { formatHoldingCell, formatHoldingMoney } from '@/lib/taxes/holding-money';
import { verifiedPortfolioHistory } from '@/lib/portfolio-history';
import { isYouTubeChannelUrl, isVideoTimestamp } from '@/lib/ui/youtube-video';
import { extractionFailureText } from '@/lib/knowledge/job-feedback';
import { formatMoney, naFor } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';

const t: TranslateFn = ((key: string) => key) as unknown as TranslateFn;

describe('mutantes holding-money', () => {
    it('coste undefined o cadena vacia con cantidad > 0: coste desconocido (N/D)', () => {
        expect(formatHoldingCell('cost_basis', undefined, { quantity: 5, cost_basis: undefined, currency: 'EUR' })).toBe(naFor('es'));
        expect(formatHoldingCell('cost_basis', '', { quantity: 5, cost_basis: '', currency: 'EUR' })).toBe(naFor('es'));
        expect(formatHoldingCell('cost_basis', Number.NaN, { quantity: 5, cost_basis: Number.NaN, currency: 'EUR' })).toBe(naFor('es'));
        // Sin cantidad numerica: coste 0 no se descarta (quantity NaN no es > 0).
        expect(formatHoldingCell('cost_basis', 0, { quantity: 'x', cost_basis: 0, currency: 'EUR' }))
            .toBe(formatMoney(0, 'EUR', undefined, undefined, 'es'));
    });

    it('divisa en minusculas se normaliza a mayusculas', () => {
        expect(formatHoldingMoney(100, 'usd')).toBe(formatMoney(100, 'USD', undefined, undefined, 'es'));
        expect(formatHoldingMoney(100, ' eur ')).toBe(formatMoney(100, 'EUR', undefined, undefined, 'es'));
        // No son 3 letras: cae a EUR.
        expect(formatHoldingMoney(100, 'US D')).toBe(formatMoney(100, 'EUR', undefined, undefined, 'es'));
    });
});

describe('mutantes portfolio-history', () => {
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

    it('tolerancia 1e-7: dentro pasa, fuera reinicia la serie', () => {
        const base = [
            row('2026-01-01', 100, 0, 0, 0),
            row('2026-01-02', 101, 0, 0.01, 0.01),
        ];
        // Desviacion de 5e-9 en el retorno implícito (total 113.0200005): pasa.
        const dentro = [...base, row('2026-01-03', 113.0200005, 10, 0.02, 0.0302)];
        expect(verifiedPortfolioHistory(dentro, 'EUR')).toBeDefined();
        // Desviacion de ~1e-5 (total 113.021): reinicia -> menos de 2 puntos -> undefined.
        const fuera = [...base, row('2026-01-03', 113.021, 10, 0.02, 0.0302)];
        expect(verifiedPortfolioHistory(fuera, 'EUR')).toBeUndefined();
    });

    it('foto con valor 0 o negativo, fecha mal formada o flujo no finito: fuera de la serie', () => {
        const buena = [
            row('2026-01-01', 100, 0, 0, 0),
            row('2026-01-02', 101, 0, 0.01, 0.01),
            row('2026-01-03', 102.01, 0, 0.01, 0.0201),
        ];
        expect(verifiedPortfolioHistory(buena, 'EUR')).toBeDefined();
        const conCero = [row('2025-12-31', 0, 0, 0, 0), ...buena];
        expect(verifiedPortfolioHistory(conCero, 'EUR')?.dates).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
        const conNegativo = [row('2025-12-31', -5, 0, 0, 0), ...buena];
        expect(verifiedPortfolioHistory(conNegativo, 'EUR')?.dates).toHaveLength(3);
        const conFechaRara = [row('01/01/2026', 99, 0, 0, 0), ...buena];
        expect(verifiedPortfolioHistory(conFechaRara, 'EUR')?.dates).toHaveLength(3);
        const conFlujoNaN = [row('2025-12-31', 99, Number.NaN, 0, 0), ...buena];
        expect(verifiedPortfolioHistory(conFlujoNaN, 'EUR')?.dates).toHaveLength(3);
    });

    it('base de reconstruccion sin validez propia no fija fecha de corte', () => {
        // Fila rebuild invalida (divisa distinta): resetea pero rebuildReset queda null.
        const rows = [
            row('2026-01-01', 100, 0, 0, 0),
            row('2026-01-02', 101, 0, 0.01, 0.01, { metadata: { twr_base_after_scope_change: true }, base_currency: 'USD' }),
            row('2026-01-03', 102.01, 0, 0.01, 0.0201),
        ];
        const out = verifiedPortfolioHistory(rows, 'EUR');
        // La USD invalida resetea la serie; 01-03 sola no llega a 2 puntos.
        expect(out).toBeUndefined();
    });
});

describe('mutantes youtube-video', () => {
    it('username y password se rechazan por separado', () => {
        expect(isYouTubeChannelUrl('https://user@www.youtube.com/@Canal')).toBe(false);
        expect(isYouTubeChannelUrl('https://:pass@www.youtube.com/@Canal')).toBe(false);
        expect(isYouTubeChannelUrl('https://user:pass@www.youtube.com/@Canal')).toBe(false);
        expect(isYouTubeChannelUrl('https://www.youtube.com/@Canal')).toBe(true);
    });

    it('ano de siglo: bisiesto solo si divisible por 400', () => {
        expect(isVideoTimestamp('2000-02-29T00:00:00Z')).toBe(true);
        expect(isVideoTimestamp('2100-02-29T00:00:00Z')).toBe(false);
        expect(isVideoTimestamp('1900-02-29T00:00:00Z')).toBe(false);
        expect(isVideoTimestamp('2400-02-29T00:00:00Z')).toBe(true);
    });
});

describe('mutantes job-feedback', () => {
    it('la palabra «quota» sola (sin 429) tambien es indisponibilidad', () => {
        expect(extractionFailureText('monthly quota exhausted', t)).toBe('knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('credit balance too low', t)).toBe('knowledge.jobFeedback.unavailable');
        expect(extractionFailureText('crédito agotado', t)).toBe('knowledge.jobFeedback.unavailable');
    });
});

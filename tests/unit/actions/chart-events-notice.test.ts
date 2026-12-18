import { beforeEach, describe, expect, it, vi } from 'vitest';

const { request, user, translate } = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn(), translate: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));
vi.mock('@/lib/research/client', () => ({ researchRequest: request }));
vi.mock('@/lib/i18n/server', () => ({ getT: async () => translate }));

import { getChartEvents } from '@/lib/actions/price-events.actions';
import { createTranslator } from '@/lib/i18n/translate';

// El texto fijo que emite company_events_service.stored_holding (backend).
const BACKEND_NOTICE = 'Coste medio no comparable: faltan cantidades/costes válidos o las divisas no coinciden. No se ha inferido un tipo de cambio.';

describe('getChartEvents: aviso de calidad del coste medio', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        user.mockResolvedValue({ id: 'tenant-one' });
        translate.mockImplementation((key: string) => `<${key}>`);
    });

    it('propaga holding.notice traducido cuando coincide con el texto fijo del backend', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: [], holding: { average_cost: null, first_buy_date: '2026-01-10', notice: BACKEND_NOTICE } }
            : { currency: 'USD', consensus: { mean: null } });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.holdingNotice).toBe('<research.chart.holdingNotice>');
        expect(result.averageCost).toBeNull();
        expect(result.firstBuyDate).toBe('2026-01-10');
        expect(translate).toHaveBeenCalledWith('research.chart.holdingNotice');
    });

    it.each([
        ['es', 'Precio medio combinado: incluye operaciones importadas y coste del extracto IBKR sin verificar.'],
        ['en', 'Combined average cost: includes imported trades and unverified IBKR statement cost.'],
    ] as const)('coste mixto conserva la cifra y comunica ambas fuentes (%s)', async (locale, expected) => {
        translate.mockImplementation(createTranslator(locale));
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { currency: 'USD', events: [], holding: { average_cost: 120, notice: 'Precio medio combinado: incluye operaciones importadas y coste del extracto IBKR sin verificar.' } }
            : { consensus: null });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.averageCost).toBe(120);
        expect(result.holdingNotice).toBe(expected);
        expect(translate).toHaveBeenCalledWith('research.chart.holdingNoticeMixed');
    });

    it('deja pasar tal cual un aviso que no reconoce', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: [], holding: { average_cost: null, first_buy_date: null, notice: 'aviso nuevo del motor' } }
            : { currency: null, consensus: null });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.holdingNotice).toBe('aviso nuevo del motor');
        expect(translate).not.toHaveBeenCalled();
    });

    it('sin posición o con coste comparable no hay aviso', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: [], holding: { average_cost: 151.25, first_buy_date: '2026-01-10' } }
            : { currency: 'USD', consensus: { mean: 200 } });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.holdingNotice).toBeNull();
        expect(result.averageCost).toBe(151.25);
        request.mockResolvedValue({ events: [], holding: null });
        expect((await getChartEvents('AAPL', '2026-01-01', '2026-02-01')).holdingNotice).toBeNull();
    });

    it('el fallo del timeline deja el aviso en null sin romper el objetivo', async () => {
        request.mockImplementation(async (url: string) => {
            if (url.includes('/events/timeline')) throw new Error('backend caído');
            return { currency: 'USD', consensus: { mean: 210 } };
        });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.holdingNotice).toBeNull();
        expect(result.events).toEqual([]);
        expect(result.target).toBe(210);
    });

    it('propaga la divisa del timeline para el coste medio (subunidad GBp incluida)', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { currency: 'GBp', events: [], holding: { average_cost: 650, first_buy_date: '2026-01-10' } }
            : { currency: 'GBp', consensus: { mean: 900 } });
        const result = await getChartEvents('HSBA.L', '2026-01-01', '2026-02-01');
        expect(result.averageCost).toBe(650);
        expect(result.averageCostCurrency).toBe('GBp');
    });

    it('rechaza ticker o fechas con forma no válida antes de llamar al motor', async () => {
        await expect(getChartEvents('aapl!', '2026-01-01', '2026-02-01')).rejects.toThrow('Rango o empresa no válido');
        await expect(getChartEvents('AAPL', '01/01/2026', '2026-02-01')).rejects.toThrow('Rango o empresa no válido');
        expect(request).not.toHaveBeenCalled();
    });

    it('filtra eventos incompletos y objetivos no positivos o no finitos', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: [{ date: '2026-01-05', source: 's', kind: 'news' }, { date: '', source: 's' }, null], holding: null }
            : { currency: 'USD', consensus: { mean: -3 } });
        let result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.events).toHaveLength(1);
        expect(result.target).toBeNull();
        expect(result.targetCurrency).toBe('USD');
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: [] }
            : { consensus: { mean: Number.POSITIVE_INFINITY } });
        result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.target).toBeNull();
        expect(result.targetCurrency).toBeNull();
    });
});

describe('getChartEvents: aviso de recorte del timeline (#6009)', () => {
    const EV = (n: number) => Array.from({ length: n }, (_, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, source: 'dividend', kind: 'dividend', description: 'x' }));
    const BACKEND_TIMELINE_NOTICE = 'Se muestran solo los eventos más recientes del rango. Hay eventos omitidos; el primer día mostrado puede estar incompleto. Reduce el rango de fechas para consultar el resto.';
    beforeEach(() => {
        vi.clearAllMocks();
        user.mockResolvedValue({ id: 'tenant-one' });
        translate.mockImplementation((key: string) => `<${key}>`);
    });

    it('el notice fijo del backend se sirve traducido', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: EV(500), holding: null, total: 1234, truncated: true, returned_desde: '2025-06-01', returned_hasta: '2026-02-01', notice: BACKEND_TIMELINE_NOTICE }
            : { currency: 'USD', consensus: { mean: null } });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(translate).toHaveBeenCalledWith('research.chart.eventsTruncatedNotice');
        expect(result.eventsNotice).toBe('<research.chart.eventsTruncatedNotice>');
        expect(result.holdingNotice).toBeNull();
    });

    it('un notice desconocido del backend pasa tal cual', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: EV(3), holding: null, notice: 'aviso de recorte del motor' }
            : { currency: null, consensus: null });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.eventsNotice).toBe('aviso de recorte del motor');
        expect(translate).not.toHaveBeenCalledWith('research.chart.eventsTruncatedNotice');
    });

    it('truncated + total sin notice compone el aviso con shown/total', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: EV(500), holding: null, total: 1234, truncated: true }
            : { currency: null, consensus: null });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(translate).toHaveBeenCalledWith('research.chart.eventsNotice', { shown: 500, total: 1234 });
        expect(result.eventsNotice).toBe('<research.chart.eventsNotice>');
    });

    it('sin recorte no hay aviso de eventos', async () => {
        request.mockImplementation(async (url: string) => url.includes('/events/timeline')
            ? { events: EV(4), holding: null, total: 4, truncated: false }
            : { currency: null, consensus: null });
        const result = await getChartEvents('AAPL', '2026-01-01', '2026-02-01');
        expect(result.eventsNotice).toBeNull();
        request.mockResolvedValue({ events: EV(2), holding: null });
        expect((await getChartEvents('AAPL', '2026-01-01', '2026-02-01')).eventsNotice).toBeNull();
    });
});

describe('getChartEvents: cuarentena del valor justo en el gráfico', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        user.mockResolvedValue({ id: 'tenant-one' });
        translate.mockImplementation((key: string) => `<${key}>`);
    });

    const withFair = (fair: Record<string, unknown>) => {
        request.mockImplementation(async (url: string) => {
            if (url.includes('/events/timeline')) return { events: [], holding: null };
            if (url.includes('/fair-value')) return fair;
            return { currency: 'USD', consensus: { mean: 210 } };
        });
    };
    const base = { value: 2684, currency: 'USD', label: 'Motor orientativo', source: 'motor_orientativo', publishable: false, stale: false };

    it('extremo no publicable (26,84x) no llega como línea: la tarjeta vecina lo retiene', async () => {
        withFair({ ...base, plausibility_warning: { ratio_to_price: 26.84, band: [0.2, 5] } });
        const result = await getChartEvents('PRM', '2026-01-01', '2026-02-01');
        expect(result.fairValue).toBeNull();
        expect(result.target).toBe(210);
    });

    it('extremo por debajo (0,11x) y aviso sin ratio legible también se retienen', async () => {
        withFair({ ...base, value: 11, plausibility_warning: { ratio_to_price: 0.11, band: [0.2, 5] } });
        expect((await getChartEvents('AMD', '2026-01-01', '2026-02-01')).fairValue).toBeNull();
        withFair({ ...base, plausibility_warning: { band: [0.2, 5] } });
        expect((await getChartEvents('AMD', '2026-01-01', '2026-02-01')).fairValue).toBeNull();
    });

    it('orientativo dentro de banda y publicable revisado siguen visibles', async () => {
        withFair({ ...base, value: 150, plausibility_warning: { ratio_to_price: 1.5, band: [0.2, 5] } });
        expect((await getChartEvents('AAPL', '2026-01-01', '2026-02-01')).fairValue)
            .toMatchObject({ value: 150, publishable: false });
        withFair({ ...base, publishable: true, plausibility_warning: { ratio_to_price: 26.84, band: [0.2, 5] } });
        expect((await getChartEvents('PRM', '2026-01-01', '2026-02-01')).fairValue)
            .toMatchObject({ value: 2684, publishable: true });
        withFair({ ...base, value: 150, publishable: true });
        expect((await getChartEvents('AAPL', '2026-01-01', '2026-02-01')).fairValue)
            .toMatchObject({ value: 150, currency: 'USD', publishable: true, stale: false });
    });
});

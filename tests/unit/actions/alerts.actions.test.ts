import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser, invalidate } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    invalidate: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: (_key: string, fetcher: () => Promise<unknown>) => fetcher() }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate } }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));

import { AppError } from '@/lib/types/errors';
import {
    actOnTriggeredAlert,
    createAlert,
    deleteAlert,
    getAlertAnalysis,
    getAlertTickerQuote,
    getAlertInbox,
    getUserAlerts,
    getUserAlertsResult,
    getRecentTriggeredAlerts,
    setAlertSnooze,
    updateAlert,
} from '@/lib/actions/alerts.actions';

const rule = {
    id: 7,
    active: true,
    rule_type: 'price_above',
    condition: { operator: '>', value: 150 },
    channels: ['in_app'],
    trigger_count: 2,
    last_evaluated_at: '2026-10-27T10:00:00Z',
    last_value: '151.2',
    last_result: { status: 'triggered' },
    last_triggered_at: '2026-10-27T10:00:01Z',
    created_at: '2026-10-01T00:00:00Z',
    updated_at: '2026-10-27T10:00:01Z',
    metadata: { ticker: 'AAPL' },
};

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
});

describe('updateAlert / setAlertSnooze (PATCH compartido)', () => {
    it('rechaza un alertId no numérico antes de llamar al backend', async () => {
        const input = { symbol: 'AAPL', type: 'price_above' as const, condition: { operator: '>' as const, value: 150 } };
        await expect(updateAlert('abc', input)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        await expect(updateAlert('', input)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        await expect(setAlertSnooze('7x', null)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        await expect(setAlertSnooze('', null)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('updateAlert valida la entrada antes del PATCH', async () => {
        await expect(updateAlert('7', { symbol: '', type: 'news' as const, condition: { operator: '==' as const, value: 'x' } }))
            .rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'symbol' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('updateAlert normaliza el ticker y envía el PATCH con el contrato, invalidando la caché del usuario', async () => {
        researchRequest.mockResolvedValueOnce(rule);
        const alert = await updateAlert('7', { symbol: ' aapl ', type: 'price_below' as const, condition: { operator: '<' as const, value: 120 } });
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/rules/7', {
            method: 'PATCH',
            body: JSON.stringify({ ticker: 'AAPL', alert_type: 'price_below', operator: '<', value: 120 }),
        });
        expect(alert).toMatchObject({ _id: '7', symbol: 'AAPL' });
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:active');
    });

    it('una regla sin campos opcionales mapea los valores por defecto (canal in_app, 0 disparos, sin fecha)', async () => {
        researchRequest.mockResolvedValueOnce({
            ...rule, channels: null, trigger_count: null, last_triggered_at: null,
            last_evaluated_at: null, last_value: null, last_result: null,
        });
        const alert = await updateAlert('7', { symbol: 'AAPL', type: 'news' as const, condition: { operator: '==' as const, value: 'x' } });
        expect(alert).toMatchObject({ channels: ['in_app'], triggerCount: 0, lastValue: null });
        expect(alert.lastTriggered).toBeUndefined();
        expect(alert.lastResultStatus).toBeUndefined();
    });

    it('setAlertSnooze envía la fecha ISO o null (reactivar) tal cual', async () => {
        researchRequest.mockResolvedValue(rule);
        await setAlertSnooze('7', '2026-12-10T00:00:00.000Z');
        expect(researchRequest).toHaveBeenLastCalledWith('/api/alerts/rules/7', {
            method: 'PATCH',
            body: JSON.stringify({ snoozed_until: '2026-12-10T00:00:00.000Z' }),
        });
        await setAlertSnooze('7', null);
        expect(researchRequest).toHaveBeenLastCalledWith('/api/alerts/rules/7', {
            method: 'PATCH',
            body: JSON.stringify({ snoozed_until: null }),
        });
    });
});

describe('createAlert', () => {
    it('normaliza el símbolo (trim + mayúsculas), asegura la empresa y crea la regla', async () => {
        researchRequest.mockResolvedValueOnce({}).mockResolvedValueOnce(rule);
        const alert = await createAlert({ symbol: ' aapl ', type: 'price_above', condition: { operator: '>', value: 150 } });
        expect(researchRequest).toHaveBeenNthCalledWith(1, '/api/companies/ensure', expect.objectContaining({ body: JSON.stringify({ ticker: 'AAPL' }) }));
        expect(researchRequest).toHaveBeenNthCalledWith(2, '/api/alerts', expect.objectContaining({
            body: JSON.stringify({ ticker: 'AAPL', alert_type: 'price_above', operator: '>', value: 150 }),
        }));
        expect(alert).toMatchObject({
            _id: '7', symbol: 'AAPL', type: 'price_above', isActive: true,
            triggerCount: 2, lastValue: '151.2', lastResultStatus: 'triggered',
        });
    });

    it('invalida solo las claves de caché del usuario autenticado', async () => {
        researchRequest.mockResolvedValueOnce({}).mockResolvedValueOnce(rule);
        await createAlert({ symbol: 'AAPL', type: 'news', condition: { operator: '==', value: 'any' } });
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:active');
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:recent:3');
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:recent:10');
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:recent:20');
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:recent:30');
        expect(invalidate).toHaveBeenCalledTimes(5);
    });

    it.each(['', 'a b', 'MSFT;DROP', 'símbolo-larguísimo-de-más-de-veinte', 'AAPL$'])(
        'símbolo %j -> ValidationError antes de tocar el backend',
        async (symbol) => {
            await expect(createAlert({ symbol, type: 'news', condition: { operator: '==', value: 'x' } }))
                .rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'symbol' });
            expect(researchRequest).not.toHaveBeenCalled();
        },
    );

    it.each([0, -5, Number.NaN, 'abc'])(
        'umbral de precio %s -> ValidationError "mayor que 0" (nunca se guarda un umbral inútil)',
        async (value) => {
            await expect(createAlert({ symbol: 'AAPL', type: 'price_below', condition: { operator: '<', value } }))
                .rejects.toMatchObject({ code: 'VALIDATION_ERROR', message: 'El precio debe ser mayor que 0' });
            expect(researchRequest).not.toHaveBeenCalled();
        },
    );

    it('mapea defaults: sin canales -> in_app, sin trigger_count -> 0, sin valor -> null', async () => {
        researchRequest.mockResolvedValueOnce({}).mockResolvedValueOnce({
            ...rule, channels: undefined, trigger_count: undefined, last_value: undefined, last_result: undefined,
        });
        const alert = await createAlert({ symbol: 'AAPL', type: 'news', condition: { operator: '==', value: 'any' } });
        expect(alert.channels).toEqual(['in_app']);
        expect(alert.triggerCount).toBe(0);
        expect(alert.lastValue).toBeNull();
        expect(alert.lastResultStatus).toBeUndefined();
    });
});

describe('getUserAlerts: paginación completa de /api/alerts/rules', () => {
    const pageOf = (from: number, count: number) =>
        Array.from({ length: count }, (_, i) => ({ ...rule, id: from + i }));

    it('pide limit=500 explícito (el defecto del backend, 100, cortaría la lista)', async () => {
        researchRequest.mockResolvedValue([rule]);
        await getUserAlerts();
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/rules?active=true&limit=500&offset=0');
    });

    it('con página llena sigue pidiendo hasta la primera corta y entrega las 502', async () => {
        researchRequest
            .mockResolvedValueOnce(pageOf(1, 500))
            .mockResolvedValueOnce(pageOf(501, 2))
            .mockResolvedValue([]);
        const alerts = await getUserAlerts();
        expect(alerts).toHaveLength(502);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/rules?active=true&limit=500&offset=500');
    });

    it('backend que no avanza (página repetida) -> error, NUNCA lista parcial', async () => {
        researchRequest.mockResolvedValue(pageOf(1, 500));
        await expect(getUserAlerts()).rejects.toThrow(/no avanza/);
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'unknown' });
    });
});

describe('getUserAlertsResult: causa explícita, nunca inventada', () => {
    it('OK -> alertas mapeadas', async () => {
        researchRequest.mockResolvedValue([rule]);
        const result = await getUserAlertsResult();
        expect(result).toEqual({ ok: true, alerts: [expect.objectContaining({ _id: '7', symbol: 'AAPL' })] });
    });

    it('sesión ausente (AUTH_ERROR, lanzada antes del backend) -> session', async () => {
        requireAuthenticatedUser.mockRejectedValue(new AppError('No autenticado', 'AUTH_ERROR', 401));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'session' });
    });

    it('401 del backend NO es session: puede ser firma de servidor errónea -> unknown', async () => {
        researchRequest.mockRejectedValue(new AppError('401', 'RESEARCH_API_ERROR', 401));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'unknown' });
    });

    it('403 -> forbidden, 429 -> rate, 5xx -> offline', async () => {
        researchRequest.mockRejectedValue(new AppError('x', 'RESEARCH_API_ERROR', 403));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'forbidden' });
        researchRequest.mockRejectedValue(new AppError('x', 'RESEARCH_API_ERROR', 429));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'rate' });
        researchRequest.mockRejectedValue(new AppError('x', 'RESEARCH_API_ERROR', 502));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'offline' });
    });

    it('fallo de red sin AppError -> offline; error cualquiera -> unknown', async () => {
        researchRequest.mockRejectedValue(new Error('fetch failed: ECONNREFUSED'));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'offline' });
        researchRequest.mockRejectedValue(new Error('cosa rara'));
        expect(await getUserAlertsResult()).toEqual({ ok: false, cause: 'unknown' });
    });

    it('un redirect de Next se relanza tal cual, nunca se traga como error', async () => {
        const redirect = Object.assign(new Error('NEXT_REDIRECT'), { digest: 'NEXT_REDIRECT;replace;/sign-in;307;' });
        researchRequest.mockRejectedValue(redirect);
        await expect(getUserAlertsResult()).rejects.toBe(redirect);
    });
});

describe('deleteAlert', () => {
    it.each(['abc', '1 OR 1=1', '-3', '1.5', ''])('id %j -> ValidationError antes de borrar', async (alertId) => {
        await expect(deleteAlert(alertId)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('borra la regla e invalida las cachés del usuario', async () => {
        researchRequest.mockResolvedValue({});
        await deleteAlert('7');
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/rules/7', { method: 'DELETE' });
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:active');
    });
});

describe('getRecentTriggeredAlerts', () => {
    const row = {
        id: 3, title: 'AAPL > 150', message: 'Se disparó', severity: 'info', status: 'sent',
        alert_type: 'price_above', channels: ['in_app'], metadata: { deliveries: { in_app: { status: 'sent' } } },
        ticker: 'AAPL', last_triggered_at: '2026-10-27T10:00:01Z', source_url: 'https://sec.gov/x',
        company_name: 'Apple', event_date: '2026-10-26', event_date_source: 'filing', event_form: '8-K',
        event_headline: 'Resultados', created_at: '2026-10-01T00:00:00Z',
    };

    const response = {
        items: [{ ...row, severity: 'high', status: 'open' }],
        total: 37, limit: 15, offset: 30, priority_only: true,
        open_count: { open: 32, critical: 1, high: 30, medium: 1, low: 0, info: 0 },
    };

    it('mantiene el total global de la lectura al pedir la última página', async () => {
        researchRequest.mockResolvedValue(response);
        const { recent, page } = await getAlertInbox(30, true);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/inbox?limit=15&offset=30&priority_only=true');
        expect(recent).toHaveLength(1);
        expect(page).toEqual({ offset: 30, limit: 15, total: 37, priorityOnly: true, openCount: response.open_count });
    });

    it.each([
        { total: 2 },
        { offset: 0 },
        { items: [] },
        { items: [{ ...row, severity: 'high', status: 'resolved' }] },
        { items: [{ ...row, severity: 'medium', status: 'open' }] },
        { open_count: { ...response.open_count, high: 5 } },
    ])('no presenta como global una página incoherente (%j)', async (invalid) => {
        researchRequest.mockResolvedValue({ ...response, ...invalid });
        await expect(getAlertInbox(30)).rejects.toThrow();
        expect(researchRequest).toHaveBeenCalledTimes(1);
    });

    it('un motor anterior puede abrir el historial al agotarse la prioridad: respeta la selección del usuario', async () => {
        const previous = {
            ...response, items: [row], total: 1, offset: 0, priority_only: false,
            open_count: { open: 1, critical: 0, high: 0, medium: 0, low: 0, info: 1 },
        };
        researchRequest.mockResolvedValue(previous);
        expect(await getAlertInbox(15, true)).toEqual({
            recent: [],
            page: { offset: 0, limit: 15, total: 1, priorityOnly: true, openCount: previous.open_count },
        });
        expect((await getAlertInbox(0, false)).recent).toHaveLength(1);
        researchRequest.mockResolvedValue({ ...previous, open_count: { open: 1, high: 1 } });
        await expect(getAlertInbox()).rejects.toThrow();
        researchRequest.mockResolvedValue(response);
        await expect(getAlertInbox(30, false)).rejects.toThrow();
    });

    it('solo un motor anterior con 404 permite la muestra sin resumen, no una denegación', async () => {
        researchRequest.mockRejectedValueOnce(new AppError('unknown', 'RESEARCH_API_ERROR', 404)).mockResolvedValueOnce([row]);
        const fallback = await getAlertInbox();
        expect(fallback.page).toBeNull();
        expect(fallback.recent).toHaveLength(1);
        expect(researchRequest).toHaveBeenLastCalledWith('/api/alerts?limit=30');
        researchRequest.mockRejectedValueOnce(new AppError('forbidden', 'RESEARCH_API_ERROR', 403));
        await expect(getAlertInbox()).rejects.toMatchObject({ statusCode: 403 });
        expect(researchRequest).toHaveBeenCalledTimes(3);
    });

    it.each([-1, 0.5, Infinity, NaN])('rechaza un desplazamiento inválido %s', async (offset) => {
        await expect(getAlertInbox(offset)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('mapea la fila con su hora de disparo real y su fuente', async () => {
        researchRequest.mockResolvedValue([row]);
        const [alert] = await getRecentTriggeredAlerts(10);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts?limit=10');
        expect(alert).toMatchObject({
            id: 3, ticker: 'AAPL', triggeredAt: '2026-10-27T10:00:01Z',
            sourceUrl: 'https://sec.gov/x', companyName: 'Apple', eventHeadline: 'Resultados',
            deliveries: { in_app: { status: 'sent' } },
        });
    });

    it('conserva el emisor y la prioridad original válida sin elevar la severidad de la lista', async () => {
        researchRequest.mockResolvedValue([
            { ...row, company_id: 7, severity: 'medium', metadata: { severity_original: 'critical' } },
            { ...row, id: 4, severity: 'medium', metadata: { severity_original: 'invalid' } },
        ]);
        const [first, second] = await getRecentTriggeredAlerts();
        expect(first).toMatchObject({ companyId: 7, severity: 'medium', originalSeverity: 'critical' });
        expect(second.originalSeverity).toBeUndefined();
    });

    it('fila antigua sin last_triggered_at: triggeredAt queda null, no se inventa con created_at', async () => {
        researchRequest.mockResolvedValue([{ ...row, last_triggered_at: null, metadata: undefined }]);
        const [alert] = await getRecentTriggeredAlerts();
        expect(alert.triggeredAt).toBeNull();
        expect(alert.deliveries).toEqual({});
        expect(alert.createdAt).toBe('2026-10-01T00:00:00Z');
    });

    it('respuesta null -> lista vacía', async () => {
        researchRequest.mockResolvedValue(null);
        expect(await getRecentTriggeredAlerts()).toEqual([]);
    });

    it('una fila con campos opcionales a null mapea los valores por defecto sin inventar datos', async () => {
        researchRequest.mockResolvedValue([{
            ...row, channels: null, ticker: null, source_url: null,
            company_name: null, event_date: null, event_date_source: null,
            event_form: null, event_headline: null,
        }]);
        const [alert] = await getRecentTriggeredAlerts();
        expect(alert).toMatchObject({
            channels: [], ticker: null, sourceUrl: null, companyName: null,
            eventDate: null, eventDateSource: null, eventForm: null, eventHeadline: null,
        });
    });
});

describe('actOnTriggeredAlert y getAlertAnalysis', () => {
    const row = {
        id: 12, title: 'AAPL > 150', message: 'Se disparó', severity: 'high', status: 'acknowledged',
        alert_type: 'price_above', channels: ['in_app'], metadata: { deliveries: {} },
        ticker: 'AAPL', last_triggered_at: '2026-10-27T10:00:01Z', source_url: null,
        created_at: '2026-10-01T00:00:00Z',
    };

    it('envía la acción de triaje al backend e invalida las cachés', async () => {
        researchRequest.mockResolvedValue(row);
        const result = await actOnTriggeredAlert(12, 'acknowledge');
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/12/action', {
            method: 'POST',
            body: JSON.stringify({ action: 'acknowledge', actor: 'user' }),
        });
        expect(result.status).toBe('acknowledged');
        expect(invalidate).toHaveBeenCalledWith('alerts:user:tenant-one:active');
    });

    it('rechaza ids o acciones inválidas antes de llamar al backend', async () => {
        await expect(actOnTriggeredAlert(0, 'acknowledge')).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        await expect(actOnTriggeredAlert(5, 'bad' as never)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'action' });
        await expect(getAlertAnalysis(-1)).rejects.toMatchObject({ code: 'VALIDATION_ERROR', field: 'alertId' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('consulta el análisis de la alerta', async () => {
        const analysis = { alert_id: 12, versions: [] };
        researchRequest.mockResolvedValue(analysis);
        expect(await getAlertAnalysis(12)).toEqual(analysis);
        expect(researchRequest).toHaveBeenCalledWith('/api/alerts/12/analysis');
    });
});

describe('getAlertTickerQuote', () => {
    it('normaliza peniques GBX a GBP y conserva divisa sin inventar USD', async () => {
        researchRequest.mockResolvedValueOnce({ price: 1500, currency: 'GBX', trading_date: '2026-12-01' });
        expect(await getAlertTickerQuote('cgeo.l')).toEqual({
            symbol: 'CGEO.L',
            price: 15,
            currency: 'GBP',
            tradingDate: '2026-12-01',
        });

        researchRequest.mockResolvedValueOnce({ price: 42.5, currency: null, regular_close_date: '2026-12-01' });
        expect(await getAlertTickerQuote('ACME')).toEqual({
            symbol: 'ACME',
            price: 42.5,
            currency: null,
            tradingDate: '2026-12-01',
        });
    });

    it('devuelve null ante precio ausente o fallo del backend', async () => {
        researchRequest.mockResolvedValueOnce({ price: null, currency: 'USD' });
        expect(await getAlertTickerQuote('AAPL')).toBeNull();
        researchRequest.mockRejectedValueOnce(new Error('offline'));
        expect(await getAlertTickerQuote('AAPL')).toBeNull();
    });
});

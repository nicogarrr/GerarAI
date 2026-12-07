import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers GET de las lecturas de montaje de la ficha que eran server
// actions de cliente (EN SERIE en prod, medido 7-dic-2026): último job de
// tesis y eventos del gráfico. Mismo contrato que app/api/home/*: 401 sin
// sesión antes de validar entrada, {data, error} con clave genérica,
// Cache-Control no-store y Server-Timing.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getLatestThesisJob: vi.fn(),
    getChartEvents: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/thesis-jobs.actions', () => ({ getLatestThesisJob: h.getLatestThesisJob }));
vi.mock('@/lib/actions/price-events.actions', () => ({ getChartEvents: h.getChartEvents }));

import { GET as latestJobGET } from '@/app/api/companies/[ticker]/thesis-jobs/latest/route';
import { GET as chartEventsGET } from '@/app/api/companies/[ticker]/chart-events/route';
import { NextRequest } from 'next/server';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new NextRequest(`http://localhost${url}`);
const params = (ticker: string) => ({ params: Promise.resolve({ ticker }) });
const EMPTY_EVENTS = {
    events: [], averageCost: null, firstBuyDate: null, holdingNotice: null,
    eventsNotice: null, target: null, targetCurrency: null,
};

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/companies/[ticker]/thesis-jobs/latest', () => {
    it('sin sesión responde 401 y no llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await latestJobGET(req('/api/companies/KO/thesis-jobs/latest'), params('KO'));
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getLatestThesisJob).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con el job (o null) y Server-Timing', async () => {
        const job = { id: 71, ticker: 'KO', status: 'running', current_phase: null };
        h.getLatestThesisJob.mockResolvedValue(job);
        const res = await latestJobGET(req('/api/companies/KO/thesis-jobs/latest'), params('KO'));
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
        expect(await res.json()).toEqual({ data: job, error: null });
        expect(h.getLatestThesisJob).toHaveBeenCalledWith('KO');

        h.getLatestThesisJob.mockResolvedValue(null);
        const empty = await latestJobGET(req('/api/companies/KO/thesis-jobs/latest'), params('KO'));
        expect(await empty.json()).toEqual({ data: null, error: null });
    });

    it('lectura caída: fallback null con clave genérica, nunca el error crudo', async () => {
        h.getLatestThesisJob.mockRejectedValue(new Error('backend postgres://interno caído'));
        const res = await latestJobGET(req('/api/companies/KO/thesis-jobs/latest'), params('KO'));
        const body = await res.json();
        expect(body.data).toBeNull();
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('postgres');
    });
});

describe('GET /api/companies/[ticker]/chart-events', () => {
    it('sin sesión responde 401 antes de leer parámetros', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await chartEventsGET(req('/api/companies/KO/chart-events?desde=2026-01-01&hasta=2026-02-01'), params('KO'));
        expect(res.status).toBe(401);
        expect(h.getChartEvents).not.toHaveBeenCalled();
    });

    it('pasa ticker, desde y hasta a la lectura y devuelve {data, error:null}', async () => {
        const events = { ...EMPTY_EVENTS, events: [{ date: '2026-01-15', source: 'buy' }], target: 70, targetCurrency: 'USD' };
        h.getChartEvents.mockResolvedValue(events);
        const res = await chartEventsGET(req('/api/companies/CGEO.L/chart-events?desde=2026-01-01&hasta=2026-02-01'), params('CGEO.L'));
        expect(res.status).toBe(200);
        expect(h.getChartEvents).toHaveBeenCalledWith('CGEO.L', '2026-01-01', '2026-02-01');
        expect(await res.json()).toEqual({ data: events, error: null });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('rango inválido (la action valida y lanza): vacío honesto con clave genérica', async () => {
        h.getChartEvents.mockRejectedValue(new Error('Rango o empresa no válido'));
        const res = await chartEventsGET(req('/api/companies/KO/chart-events?desde=ayer&hasta=hoy'), params('KO'));
        const body = await res.json();
        expect(body.data).toEqual(EMPTY_EVENTS);
        expect(typeof body.error).toBe('string');
    });
});

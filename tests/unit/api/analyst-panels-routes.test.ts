import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers GET de los paneles diferidos de analistas de la ficha, que
// eran server actions de cliente (EN SERIE en prod, medido 8-dic-2026:
// 7245ms + 1713ms frío en /research/KO). Mismo contrato que app/api/home/*:
// 401 sin sesión antes de validar entrada, {data, error} con clave genérica,
// Cache-Control no-store y Server-Timing.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getAnalystConsensus: vi.fn(),
    getAnalystHistory: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock("@/lib/research/analyst-targets", () => ({ getAnalystConsensus: h.getAnalystConsensus }));
vi.mock('@/lib/research/analyst-history', () => ({ getAnalystHistory: h.getAnalystHistory }));

import { GET as targetsGET } from '@/app/api/companies/[ticker]/analyst-targets/route';
import { GET as historyGET } from '@/app/api/companies/[ticker]/analyst-history/route';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new Request(`http://localhost${url}`);
const params = (ticker: string) => ({ params: Promise.resolve({ ticker }) });

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/companies/[ticker]/analyst-targets', () => {
    it('sin sesión responde 401 y no llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await targetsGET(req('/api/companies/KO/analyst-targets'), params('KO'));
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getAnalystConsensus).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con el consenso y Server-Timing', async () => {
        const targets = { symbol: 'KO', consensus: 'buy' };
        h.getAnalystConsensus.mockResolvedValue(targets);
        const res = await targetsGET(req('/api/companies/KO/analyst-targets'), params('KO'));
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
        expect(await res.json()).toEqual({ data: targets, error: null });
        expect(h.getAnalystConsensus).toHaveBeenCalledWith('KO');
    });

    it('sin datos (null de la fuente): fallback null con clave genérica, nunca el error crudo', async () => {
        h.getAnalystConsensus.mockResolvedValue(null);
        const res = await targetsGET(req('/api/companies/KO/analyst-targets'), params('KO'));
        const body = await res.json();
        expect(res.status).toBe(200);
        expect(body.data).toBeNull();
        expect(typeof body.error).toBe('string');
    });

    it('lectura caída: fallback null sin filtrar el error interno', async () => {
        h.getAnalystConsensus.mockRejectedValue(new Error('backend postgres://interno caído'));
        const res = await targetsGET(req('/api/companies/KO/analyst-targets'), params('KO'));
        const body = await res.json();
        expect(body.data).toBeNull();
        expect(JSON.stringify(body)).not.toContain('postgres');
    });

    it('ticker inválido: 400 sin llamar a la lectura', async () => {
        const res = await targetsGET(req('/api/companies/BRK%2FB/analyst-targets'), params('BRK/B'));
        expect(res.status).toBe(400);
        expect(h.getAnalystConsensus).not.toHaveBeenCalled();
    });
});

describe('GET /api/companies/[ticker]/analyst-history', () => {
    it('sin sesión responde 401 y no llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await historyGET(req('/api/companies/KO/analyst-history'), params('KO'));
        expect(res.status).toBe(401);
        expect(h.getAnalystHistory).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con el historial y Server-Timing', async () => {
        const history = { symbol: 'KO', horizons: [] };
        h.getAnalystHistory.mockResolvedValue(history);
        const res = await historyGET(req('/api/companies/KO/analyst-history'), params('KO'));
        expect(res.status).toBe(200);
        expect(res.headers.get('Server-Timing') ?? '').toContain('data;dur=');
        expect(await res.json()).toEqual({ data: history, error: null });
        expect(h.getAnalystHistory).toHaveBeenCalledWith('KO');
    });

    it('sin datos o lectura caída: fallback null con clave genérica', async () => {
        h.getAnalystHistory.mockResolvedValue(null);
        const empty = await historyGET(req('/api/companies/KO/analyst-history'), params('KO'));
        expect((await empty.json()).data).toBeNull();

        h.getAnalystHistory.mockRejectedValue(new Error('backend postgres://interno caído'));
        const res = await historyGET(req('/api/companies/KO/analyst-history'), params('KO'));
        const body = await res.json();
        expect(body.data).toBeNull();
        expect(JSON.stringify(body)).not.toContain('postgres');
    });

    it('ticker inválido: 400 sin llamar a la lectura', async () => {
        const res = await historyGET(req('/api/companies/BRK%2FB/analyst-history'), params('BRK/B'));
        expect(res.status).toBe(400);
        expect(h.getAnalystHistory).not.toHaveBeenCalled();
    });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handlers GET de las secciones del inicio que aún eran server actions
// (Atención y señales de posiciones). Las server actions de un cliente se
// ejecutan EN SERIE (medido en prod: la cadena del inicio sumaba ~3,9 s);
// con route handlers el navegador lanza las lecturas en paralelo. Mismo
// contrato que app/api/home/*: 401 sin sesión antes de validar entrada,
// {data, error} con clave genérica, Cache-Control no-store y Server-Timing.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getHomeAttention: vi.fn(),
    getHoldingSignals: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/home-attention.actions', () => ({ getHomeAttention: h.getHomeAttention }));
vi.mock('@/lib/actions/holding-signals.actions', () => ({ getHoldingSignals: h.getHoldingSignals }));

import { GET as attentionGET } from '@/app/api/home/attention/route';
import { GET as holdingSignalsGET } from '@/app/api/home/holding-signals/route';
import { NextRequest } from 'next/server';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new NextRequest(`http://localhost${url}`);
const ATTENTION_FALLBACK = { thesis: { unavailable: true, items: [] }, dca: { unavailable: true, items: [] } };
const SIGNALS_FALLBACK = { fairValues: {}, dca: null };

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/home/attention', () => {
    it('sin sesión responde 401 y no llama a la lectura', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await attentionGET();
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getHomeAttention).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con no-store y Server-Timing (auth + data)', async () => {
        const state = { thesis: { unavailable: false, items: [{ id: 1 }] }, dca: { unavailable: false, items: [] } };
        h.getHomeAttention.mockResolvedValue(state);
        const res = await attentionGET();
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
        expect(await res.json()).toEqual({ data: state, error: null });
    });

    it('lectura caída: fallback no-disponible con clave genérica, nunca el error crudo', async () => {
        h.getHomeAttention.mockRejectedValue(new Error('ECONNREFUSED postgres://interno:5432'));
        const res = await attentionGET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.data).toEqual(ATTENTION_FALLBACK);
        expect(body.error).toBe('ui.sectionError.network');
        expect(JSON.stringify(body)).not.toContain('postgres');
    });
});

describe('GET /api/home/holding-signals', () => {
    it('sin sesión responde 401 antes de leer parámetros o llamar al backend', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await holdingSignalsGET(req('/api/home/holding-signals?symbols=KO'));
        expect(res.status).toBe(401);
        expect(h.getHoldingSignals).not.toHaveBeenCalled();
    });

    it('parsea symbols: trim, mayúsculas, dedupe conservando orden', async () => {
        h.getHoldingSignals.mockResolvedValue(SIGNALS_FALLBACK);
        const res = await holdingSignalsGET(req('/api/home/holding-signals?symbols=ko,%20pep%20,KO,cgeo.l'));
        expect(res.status).toBe(200);
        expect(h.getHoldingSignals).toHaveBeenCalledWith(['KO', 'PEP', 'CGEO.L']);
        expect(await res.json()).toEqual({ data: SIGNALS_FALLBACK, error: null });
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('sin symbols (o vacío) lee con lista vacía y devuelve el vacío honesto', async () => {
        h.getHoldingSignals.mockResolvedValue(SIGNALS_FALLBACK);
        const res = await holdingSignalsGET(req('/api/home/holding-signals'));
        expect(res.status).toBe(200);
        expect(h.getHoldingSignals).toHaveBeenCalledWith([]);
        expect(await res.json()).toEqual({ data: { fairValues: {}, dca: null }, error: null });
    });

    it('acota la lista a 60 símbolos (mismo tope que la action)', async () => {
        h.getHoldingSignals.mockResolvedValue(SIGNALS_FALLBACK);
        const many = Array.from({ length: 80 }, (_, i) => `S${i}`).join(',');
        await holdingSignalsGET(req(`/api/home/holding-signals?symbols=${many}`));
        expect(h.getHoldingSignals).toHaveBeenCalledWith(Array.from({ length: 60 }, (_, i) => `S${i}`));
    });

    it('lectura caída: fallback vacío con clave genérica', async () => {
        h.getHoldingSignals.mockRejectedValue(new Error('500 del backend interno'));
        const res = await holdingSignalsGET(req('/api/home/holding-signals?symbols=KO'));
        const body = await res.json();
        // La caída total marca las DOS mitades como fallidas: la UI dice
        // «no se pudo cargar», nunca «sin valor justo» / «sin nivel».
        expect(body.data).toEqual({ ...SIGNALS_FALLBACK, fairValuesFailed: true, dcaFailed: true });
        expect(body.error).toBe('ui.sectionError.server');
        expect(JSON.stringify(body)).not.toContain('backend interno');
    });
});

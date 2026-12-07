import { beforeEach, describe, expect, it, vi } from 'vitest';

// Route handler GET de la disponibilidad de IA (chat/tesis/análisis/debate):
// era una server action de cliente EN SERIE en la cadena de montaje de la
// ficha (medido en prod, 7-dic-2026). Mismo contrato que app/api/home/*:
// 401 sin sesión antes de validar entrada, {data, error}, no-store y
// Server-Timing. `feature` es un conjunto cerrado: fuera de él, 400.

const h = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getAiAvailability: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: h.requireAuthenticatedUser }));
vi.mock('@/lib/actions/ai-availability.actions', () => ({ getAiAvailability: h.getAiAvailability }));

import { GET as availabilityGET } from '@/app/api/ai/availability/route';
import { NextRequest } from 'next/server';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string) => new NextRequest(`http://localhost${url}`);
const AVAILABILITY = {
    feature: 'thesis', state: 'off', can_start: true, reason: 'not_probed', retry_after_seconds: null,
};

beforeEach(() => {
    vi.resetAllMocks();
    h.requireAuthenticatedUser.mockResolvedValue({ id: 'u1' });
});

describe('GET /api/ai/availability', () => {
    it('sin sesión responde 401 antes de validar feature', async () => {
        h.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError());
        const res = await availabilityGET(req('/api/ai/availability?feature=thesis'));
        expect(res.status).toBe(401);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getAiAvailability).not.toHaveBeenCalled();
    });

    it('feature fuera del conjunto cerrado: 400 constante sin llamar al backend', async () => {
        const res = await availabilityGET(req('/api/ai/availability?feature=root'));
        expect(res.status).toBe(400);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        expect(h.getAiAvailability).not.toHaveBeenCalled();
    });

    it('devuelve {data, error:null} con la disponibilidad y Server-Timing', async () => {
        h.getAiAvailability.mockResolvedValue(AVAILABILITY);
        const res = await availabilityGET(req('/api/ai/availability?feature=thesis'));
        expect(res.status).toBe(200);
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const timing = res.headers.get('Server-Timing') ?? '';
        expect(timing).toContain('auth;dur=');
        expect(timing).toContain('data;dur=');
        expect(await res.json()).toEqual({ data: AVAILABILITY, error: null });
        expect(h.getAiAvailability).toHaveBeenCalledWith('thesis');
    });

    it('sonda caída: fallback null con clave genérica, nunca el error crudo', async () => {
        h.getAiAvailability.mockRejectedValue(new Error('LLM probe: clave sk-12345 rechazada'));
        const res = await availabilityGET(req('/api/ai/availability?feature=chat'));
        const body = await res.json();
        expect(body.data).toBeNull();
        expect(typeof body.error).toBe('string');
        expect(JSON.stringify(body)).not.toContain('sk-12345');
    });
});

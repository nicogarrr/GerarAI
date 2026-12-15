import { describe, expect, it } from 'vitest';
import { knownQuotaBlock, knownQuotaResetAt } from '@/lib/ai/availability-reason';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';

const base: AiAvailability = {
    feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed',
    retry_after_seconds: null, resets_at: null, provider: 'gemini',
};
const future = new Date(Date.now() + 3600_000).toISOString();

describe('knownQuotaBlock: solo bloquea sin candidato disponible', () => {
    it('degradado por cuota con Gemini activo no bloquea Enviar', () => {
        const status = { ...base, state: 'degraded', can_start: true, reason: 'quota', resets_at: future } as const;
        expect(knownQuotaBlock(status)).toBe(false);
        expect(knownQuotaResetAt(status)).toBeNull();
    });

    it('pausa por cuota sin respaldo sí bloquea', () => {
        const status = { ...base, state: 'paused', can_start: false, reason: 'quota', resets_at: future, provider: null } as const;
        expect(knownQuotaBlock(status)).toBe(true);
        expect(knownQuotaResetAt(status)).toBe(future);
    });

    it('sin estado o apto no bloquea', () => {
        expect(knownQuotaBlock(null)).toBe(false);
        expect(knownQuotaBlock(base)).toBe(false);
    });
});

import { describe, expect, it } from 'vitest';

import {
    BackendStatusStabilizer,
    statusFingerprint,
    type StableProbeResult,
} from '@/lib/system/backend-status-stability';

/**
 * El degradado cambiaba de componente entre sondeos y la banda
 * aparecía/desaparecía: el estado vivo no tenía la histéresis que el
 * historial ya tenía. Estas pruebas fijan la regla general (sin
 * nombres de componente): caída, salida de caída y primer sondeo al
 * instante; ok/degradado confirmado por dos sondeos que abarquen 30 s.
 * Retener la salida de una caída dejaba «down» publicado minutos
 * después de que readiness dijera ready (2026-12-18).
 */

const T0 = Date.parse('2026-12-17T18:00:00Z');

function result(
    status: 'ok' | 'degraded' | 'down',
    nonOk: Record<string, string> = {},
    extra: Record<string, unknown> = {},
): StableProbeResult {
    return {
        status: status === 'down' ? 503 : 200,
        body: {
            status,
            components: { web: 'ok', engine: 'ok', providers: 'ok', llm: 'ok', ...nonOk },
            ...extra,
        },
    };
}

const ok = () => result('ok');
const providers = () => result('degraded', { providers: 'degraded' }, { reason: 'providers' });
const llmOnly = () => result('degraded', { llm: 'degraded' }, { reason: 'llm' });
const down = () => result('down', { engine: 'down' }, { reason: 'unreachable' });

describe('histéresis del estado publicado', () => {
    it('el primer sondeo y una caída se publican al instante', () => {
        const stabilizer = new BackendStatusStabilizer();
        expect(stabilizer.observe(providers(), T0).result.body.status).toBe('degraded');
        const fallen = stabilizer.observe(down(), T0 + 15_000);
        expect(fallen.result.body.status).toBe('down');
        expect(fallen.result.status).toBe(503);
        expect(fallen.sinceMs).toBe(T0 + 15_000);
    });

    it('un degradado de un solo sondeo no hace aparecer la banda; confirmado sí, con since del primer sondeo', () => {
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(ok(), T0);
        // Parpadeo: un sondeo degradado y vuelta a ok.
        expect(stabilizer.observe(providers(), T0 + 15_000).result.body.status).toBe('ok');
        expect(stabilizer.observe(ok(), T0 + 30_000).result.body.status).toBe('ok');
        // Degradado sostenido: se publica al segundo sondeo que abarca
        // 30 s, fechado en el primero de la racha.
        expect(stabilizer.observe(providers(), T0 + 45_000).result.body.status).toBe('ok');
        const confirmed = stabilizer.observe(providers(), T0 + 75_000);
        expect(confirmed.result.body.status).toBe('degraded');
        expect(confirmed.sinceMs).toBe(T0 + 45_000);
    });

    it('alternar de componente degradado nunca confirma: se publica el último estable', () => {
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(providers(), T0);
        // providers -> solo-IA (la banda se suprimiría) -> providers…
        for (let i = 1; i <= 6; i += 1) {
            const seen = stabilizer.observe(i % 2 ? llmOnly() : providers(), T0 + i * 15_000);
            expect(seen.result.body.reason).toBe('providers');
            expect(seen.sinceMs).toBe(T0);
        }
        // Solo-IA sostenido sí confirma, y el since sigue siendo el
        // del degradado original: el aviso no «empieza» de nuevo.
        stabilizer.observe(llmOnly(), T0 + 120_000);
        const confirmed = stabilizer.observe(llmOnly(), T0 + 150_000);
        expect(confirmed.result.body.reason).toBe('llm');
        expect(confirmed.sinceMs).toBe(T0);
    });

    it('la recuperación también se confirma: un ok suelto no retira el aviso', () => {
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(providers(), T0);
        expect(stabilizer.observe(ok(), T0 + 15_000).result.body.status).toBe('degraded');
        expect(stabilizer.observe(providers(), T0 + 30_000).result.body.status).toBe('degraded');
        stabilizer.observe(ok(), T0 + 45_000);
        const recovered = stabilizer.observe(ok(), T0 + 75_000);
        expect(recovered.result.body.status).toBe('ok');
        expect(recovered.sinceMs).toBeNull();
    });

    it('salir de una caída se publica al primer sondeo no-caído, sin retener el down', () => {
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(down(), T0);
        const recovered = stabilizer.observe(ok(), T0 + 15_000);
        expect(recovered.result.body.status).toBe('ok');
        expect(recovered.result.status).toBe(200);
        expect(recovered.sinceMs).toBeNull();
        // Volver a caer sigue siendo instantáneo, y salir a degradado
        // también, con since del degradado nuevo (no el de la caída).
        expect(stabilizer.observe(down(), T0 + 30_000).result.body.status).toBe('down');
        const degraded = stabilizer.observe(providers(), T0 + 45_000);
        expect(degraded.result.body.status).toBe('degraded');
        expect(degraded.sinceMs).toBe(T0 + 45_000);
    });

    it('un sondeo caído intercalado no bloquea la recuperación siguiente', () => {
        // Secuencia que antes nunca confirmaba: ok (pendiente), down
        // (reinicia), ok (pendiente)… el down publicado sobrevivía a
        // readiness ready. Ahora cada salida de caída publica.
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(down(), T0);
        expect(stabilizer.observe(ok(), T0 + 15_000).result.body.status).toBe('ok');
        expect(stabilizer.observe(down(), T0 + 30_000).result.body.status).toBe('down');
        expect(stabilizer.observe(ok(), T0 + 45_000).result.body.status).toBe('ok');
    });

    it('mientras espera confirmación refresca frescura/versión sin cambiar el diagnóstico', () => {
        const stabilizer = new BackendStatusStabilizer();
        stabilizer.observe(result('ok', {}, { version: 'main-aaaaaaa' }), T0);
        const held = stabilizer.observe(
            result('degraded', { providers: 'degraded' }, {
                reason: 'providers',
                version: 'main-bbbbbbb',
                freshness: { news: { lastRunAt: '2026-12-17T18:01:00Z' } },
            }),
            T0 + 15_000,
        );
        expect(held.result.body.status).toBe('ok');
        expect(held.result.body.version).toBe('main-bbbbbbb');
        expect(held.result.body.freshness).toEqual({ news: { lastRunAt: '2026-12-17T18:01:00Z' } });
    });

    it('la huella ignora frescura y versión, pero no el motivo del proveedor', () => {
        const a = result('degraded', { providers: 'degraded' }, {
            reason: 'providers',
            version: 'main-aaaaaaa',
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' }],
        });
        const b = result('degraded', { providers: 'degraded' }, {
            reason: 'providers',
            version: 'main-bbbbbbb',
            freshness: { news: { lastRunAt: '2026-12-17T18:01:00Z' } },
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' }],
        });
        const probing = result('degraded', { providers: 'degraded' }, {
            reason: 'providers',
            providerIssues: [{ key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'probing' }],
        });
        expect(statusFingerprint(a)).toBe(statusFingerprint(b));
        expect(statusFingerprint(a)).not.toBe(statusFingerprint(probing));
    });
});

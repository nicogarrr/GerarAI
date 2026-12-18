import { describe, expect, it } from 'vitest';

import {
    BACKEND_PROBE_TIMEOUT_MS,
    classifyProbeResponse,
    parseProbeSince,
    PROBE_CLIENT_TIMEOUT_MS,
    PROBE_POLL_MS,
} from '@/lib/system/status-probe-reading';

describe('classifyProbeResponse: solo el contrato confirma', () => {
    it('acepta los tres estados declarados por la sonda', () => {
        expect(classifyProbeResponse({ status: 'ok' })).toBe('ok');
        expect(classifyProbeResponse({ status: 'degraded' })).toBe('degraded');
        expect(classifyProbeResponse({ status: 'down' })).toBe('down');
    });

    it('un 5xx sin contrato, HTML o JSON ajeno es sin comprobar, no caído', () => {
        expect(classifyProbeResponse(null)).toBe('unknown');
        expect(classifyProbeResponse('<html>Bad Gateway</html>')).toBe('unknown');
        expect(classifyProbeResponse({})).toBe('unknown');
        expect(classifyProbeResponse({ status: 'maintenance' })).toBe('unknown');
        expect(classifyProbeResponse({ status: 503 })).toBe('unknown');
    });
});

describe('presupuestos de la sonda: una sola fuente, relojes anidados', () => {
    it('el cliente contiene al servidor y ambos refrescan a la misma cadencia', () => {
        // readiness (5 s) decía ready y backend-status (3 s) down sobre
        // la misma respuesta lenta bajo presión de pool; la banda
        // abortaba a los 5 s. Un presupuesto servidor compartido y un
        // cliente mayor que lo contiene evitan la contradicción.
        expect(BACKEND_PROBE_TIMEOUT_MS).toBe(5_000);
        expect(PROBE_CLIENT_TIMEOUT_MS).toBeGreaterThan(BACKEND_PROBE_TIMEOUT_MS);
        expect(PROBE_POLL_MS).toBe(60_000);
    });
});

describe('parseProbeSince: la hora del servidor, validada', () => {
    const now = Date.parse('2026-12-17T16:00:00.000Z');

    it('devuelve el since válido tal cual', () => {
        expect(parseProbeSince({ since: '2026-12-17T15:35:00.000Z' }, now))
            .toBe('2026-12-17T15:35:00.000Z');
    });

    it('sin since, ilegible o futuro no inventa hora', () => {
        expect(parseProbeSince({}, now)).toBeNull();
        expect(parseProbeSince({ since: 'ayer' }, now)).toBeNull();
        expect(parseProbeSince({ since: 123 }, now)).toBeNull();
        expect(parseProbeSince({ since: '2026-12-17T17:00:00.000Z' }, now)).toBeNull();
        // Un minuto de margen absorbe el desfase normal de reloj.
        expect(parseProbeSince({ since: '2026-12-17T16:00:30.000Z' }, now))
            .toBe('2026-12-17T16:00:30.000Z');
    });
});

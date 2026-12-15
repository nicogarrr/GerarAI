// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { BackendStatusHistory, collapseStatusTransitions } from '@/lib/system/backend-status-history';

describe('BackendStatusHistory: historial de /estado', () => {
    it('cuenta comprobaciones y operativas, con ventana declarada', () => {
        const history = new BackendStatusHistory(null);
        history.record('ok', new Date('2026-12-14T10:00:00Z'));
        history.record('ok', new Date('2026-12-14T10:01:00Z'));
        history.record('down', new Date('2026-12-14T10:02:00Z'));
        const snapshot = history.snapshot();
        expect(snapshot.since).toBe('2026-12-14T10:00:00.000Z');
        expect(snapshot.checkedAt).toBe('2026-12-14T10:02:00.000Z');
        expect(snapshot.checks).toBe(3);
        expect(snapshot.okChecks).toBe(2);
        expect(snapshot.downChecks).toBe(1);
        expect(snapshot.degradedChecks).toBe(0);
        expect(snapshot.splitChecks).toBe(3);
        // La ventana del desglose empieza en su primera comprobación.
        expect(snapshot.splitSince).toBe('2026-12-14T10:00:00.000Z');
    });

    it('solo anota transiciones confirmadas por dos sondeos, la reciente primero', () => {
        const history = new BackendStatusHistory(null);
        history.record('ok', new Date('2026-12-14T10:00:00Z'));
        history.record('ok', new Date('2026-12-14T10:01:00Z'));
        // Un sondeo suelto no alterna el historial (parpadeo caído/degradado).
        history.record('degraded', new Date('2026-12-14T10:02:00Z'));
        history.record('ok', new Date('2026-12-14T10:03:00Z'));
        expect(history.snapshot().transitions.map((t) => t.status)).toEqual(['ok']);
        history.record('degraded', new Date('2026-12-14T10:04:00Z'));
        history.record('degraded', new Date('2026-12-14T10:05:00Z'));
        expect(history.snapshot().transitions.map((t) => t.status)).toEqual(['degraded', 'ok']);
        expect(history.snapshot().degradedChecks).toBe(3);
    });

    // Dos sondeos en 10 s (caché de 5 s) no confirman transición: era el
    // parpadeo degradado/caído/degradado del historial de las capturas.
    it('un parpadeo de segundos no anota transición; un minuto sí', () => {
        const history = new BackendStatusHistory(null);
        history.record('degraded', new Date('2026-12-15T08:00:00Z'));
        history.record('down', new Date('2026-12-15T08:00:05Z'));
        history.record('down', new Date('2026-12-15T08:00:10Z'));
        history.record('degraded', new Date('2026-12-15T08:00:15Z'));
        expect(history.snapshot().transitions.map((t) => t.status)).toEqual(['degraded']);
        history.record('down', new Date('2026-12-15T08:01:00Z'));
        history.record('down', new Date('2026-12-15T08:02:00Z'));
        expect(history.snapshot().transitions.map((t) => t.status)).toEqual(['down', 'degraded']);
        // Las caídas breves siguen contando en el porcentaje.
        expect(history.snapshot().downChecks).toBe(4);
    });

    it('collapseStatusTransitions quita duplicados conservando el inicio de la racha', () => {
        expect(collapseStatusTransitions([
            { status: 'degraded', at: '2026-12-15T08:10:00Z' },
            { status: 'degraded', at: '2026-12-15T08:05:00Z' },
            { status: 'down', at: '2026-12-15T08:00:00Z' },
            { status: 'degraded', at: '2026-12-15T07:00:00Z' },
        ])).toEqual([
            { status: 'degraded', at: '2026-12-15T08:05:00Z' },
            { status: 'down', at: '2026-12-15T08:00:00Z' },
            { status: 'degraded', at: '2026-12-15T07:00:00Z' },
        ]);
    });

    it('sin comprobaciones no inventa ventana ni porcentaje', () => {
        expect(new BackendStatusHistory(null).snapshot()).toEqual({
            since: null, checkedAt: null, checks: 0, okChecks: 0,
            degradedChecks: 0, downChecks: 0, splitChecks: 0, splitSince: null,
            transitions: [], persistent: false,
        });
    });
});

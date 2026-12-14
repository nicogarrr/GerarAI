// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { BackendStatusHistory } from '@/lib/system/backend-status-history';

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

    it('sin comprobaciones no inventa ventana ni porcentaje', () => {
        expect(new BackendStatusHistory(null).snapshot()).toEqual({
            since: null, checkedAt: null, checks: 0, okChecks: 0,
            degradedChecks: 0, downChecks: 0, splitChecks: 0,
            transitions: [], persistent: false,
        });
    });
});

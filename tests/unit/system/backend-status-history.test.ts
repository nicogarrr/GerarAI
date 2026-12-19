// @vitest-environment node
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { BackendStatusHistory, collapseStatusTransitions } from '@/lib/system/backend-status-history';

describe('BackendStatusHistory: historial de /estado', () => {
    it('cuenta comprobaciones y operativas, con ventana de 30 días declarada', () => {
        const history = new BackendStatusHistory(null);
        history.record('ok', new Date('2026-12-14T10:00:00Z'));
        history.record('ok', new Date('2026-12-14T10:01:00Z'));
        history.record('down', new Date('2026-12-14T10:02:00Z'));
        const snapshot = history.snapshot(new Date('2026-12-14T10:02:00Z'));
        expect(snapshot.since).toBe('2026-12-14T10:00:00.000Z');
        expect(snapshot.checkedAt).toBe('2026-12-14T10:02:00.000Z');
        expect(snapshot.checks).toBe(3);
        expect(snapshot.okChecks).toBe(2);
        expect(snapshot.windowDays).toBe(30);
        expect(snapshot.windowChecks).toBe(3);
        expect(snapshot.windowOkChecks).toBe(2);
        expect(snapshot.windowDegradedChecks).toBe(0);
        expect(snapshot.windowProviderChecks).toBe(0);
        expect(snapshot.windowServiceDegradedChecks).toBe(0);
        expect(snapshot.windowUnclassifiedDegradedChecks).toBe(0);
        expect(snapshot.windowDownChecks).toBe(1);
    });

    // La ventana es móvil: lo de hace más de 30 días sale del recuento
    // aunque el total acumulado lo siga contando. Antes el porcentaje era
    // acumulativo desde el arranque y un incidente reciente se diluía.
    it('la ventana de 30 días excluye comprobaciones antiguas del recuento', () => {
        const history = new BackendStatusHistory(null);
        history.record('down', new Date('2026-11-01T10:00:00Z'));
        history.record('down', new Date('2026-11-01T10:01:00Z'));
        history.record('ok', new Date('2026-12-14T10:00:00Z'));
        const snapshot = history.snapshot(new Date('2026-12-14T10:00:00Z'));
        expect(snapshot.checks).toBe(3);
        expect(snapshot.windowChecks).toBe(1);
        expect(snapshot.windowOkChecks).toBe(1);
        expect(snapshot.windowDownChecks).toBe(0);
        // Y sin comprobaciones nuevas, la ventana se vacía sola al pasar.
        const later = history.snapshot(new Date('2027-01-20T10:00:00Z'));
        expect(later.windowChecks).toBe(0);
    });

    // Un fichero de la versión anterior (contadores acumulativos sin cubos)
    // conserva el total, pero su desglose no se reparte en la ventana: no
    // consta cuándo fue cada comprobación.
    it('historial guardado sin cubos no inventa el desglose de 30 días', () => {
        const dir = mkdtempSync(join(tmpdir(), 'gerarai-status-'));
        const file = join(dir, 'history.json');
        writeFileSync(file, JSON.stringify({
            since: '2026-10-01T10:00:00.000Z',
            checkedAt: '2026-12-14T10:00:00.000Z',
            checks: 1000,
            okChecks: 900,
            degradedChecks: 90,
            downChecks: 10,
            splitChecks: 1000,
            splitSince: '2026-10-01T10:00:00.000Z',
            transitions: [{ status: 'ok', at: '2026-12-14T10:00:00.000Z' }],
        }));
        const history = new BackendStatusHistory(file);
        const snapshot = history.snapshot(new Date('2026-12-14T10:00:00Z'));
        expect(snapshot.checks).toBe(1000);
        expect(snapshot.windowChecks).toBe(0);
        expect(snapshot.persistent).toBe(true);
        // Las comprobaciones nuevas sí entran en la ventana.
        history.record('degraded', new Date('2026-12-14T10:05:00Z'));
        const after = history.snapshot(new Date('2026-12-14T10:05:00Z'));
        expect(after.windowChecks).toBe(1);
        expect(after.windowDegradedChecks).toBe(1);
        // Sin clase declarada consta servicio, nunca proveedor.
        expect(after.windowServiceDegradedChecks).toBe(1);
        expect(after.windowProviderChecks).toBe(0);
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
        // La transición data del primer sondeo degradado (10:04), no del
        // que la confirma (10:05): «desde cuándo» no puede salir tarde.
        expect(history.snapshot().transitions[0]).toEqual(
            { status: 'degraded', at: '2026-12-14T10:04:00.000Z' });
        // Solo cuenta la comprobación que confirma el degradado: el
        // parpadeo de las 10:02 no infla el recuento.
        expect(history.snapshot(new Date('2026-12-14T10:05:00Z')).windowDegradedChecks).toBe(1);
    });

    // Dos sondeos en 10 s (caché de la sonda) no confirman transición: era el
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
        expect(history.snapshot().transitions[0]).toEqual(
            { status: 'down', at: '2026-12-15T08:01:00.000Z' });
        // Las caídas cuentan desde el primer sondeo (no se esconden
        // tras la histéresis), con el tope de una por minuto: 08:00:05
        // y 08:02:00.
        expect(history.snapshot(new Date('2026-12-15T08:02:00Z')).windowDownChecks).toBe(2);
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

    it('sin comprobaciones no inventa ventana ni recuento', () => {
        expect(new BackendStatusHistory(null).snapshot()).toEqual({
            since: null, checkedAt: null, checks: 0, okChecks: 0,
            windowDays: 30, windowChecks: 0, windowOkChecks: 0,
            windowDegradedChecks: 0, windowProviderChecks: 0,
            windowServiceDegradedChecks: 0, windowUnclassifiedDegradedChecks: 0,
            windowDownChecks: 0,
            transitions: [], persistent: false,
        });
    });

    // Regresión 2026-12-19: «Operativo 16/16» sobre un 68,7 % de
    // comprobaciones operativas y 31 % «con limitaciones» mezclaba
    // cuota de IA/proveedores con degradación del servicio. Ahora el
    // recuento separa proveedor de servicio y no suma parpadeos.
    it('separa proveedor de servicio y solo cuenta clases confirmadas', () => {
        const history = new BackendStatusHistory(null);
        const at = (time: string) => new Date(`2026-12-19T${time}Z`);
        history.record('ok', at('10:00:00'));
        // Cuota IA sostenida: confirma al segundo sondeo que abarca 1 min.
        history.record('degraded', at('10:01:00'), 'provider');
        history.record('degraded', at('10:02:00'), 'provider');
        history.record('degraded', at('10:03:00'), 'provider');
        // Parpadeo de servicio de 15 s: no cuenta.
        history.record('degraded', at('10:03:15'), 'service');
        history.record('degraded', at('10:03:30'), 'provider');
        // Degradación del servicio sostenida: cuenta al confirmar.
        history.record('degraded', at('10:04:00'), 'service');
        history.record('degraded', at('10:05:00'), 'service');
        const snapshot = history.snapshot(at('10:05:00'));
        expect(snapshot.windowOkChecks).toBe(1);
        expect(snapshot.windowProviderChecks).toBe(2);
        expect(snapshot.windowServiceDegradedChecks).toBe(1);
        expect(snapshot.windowDegradedChecks).toBe(3);
        expect(snapshot.windowChecks).toBe(4);
    });

    it('tope de una comprobación por minuto, con la caída nueva exenta', () => {
        const history = new BackendStatusHistory(null);
        const at = (time: string) => new Date(`2026-12-19T${time}Z`);
        history.record('ok', at('10:00:00'));
        history.record('ok', at('10:00:15'));
        history.record('ok', at('10:00:30'));
        history.record('ok', at('10:01:00'));
        // Caída 10 s después de la última contada: cuenta al instante.
        history.record('down', at('10:01:10'));
        history.record('down', at('10:01:20'));
        const snapshot = history.snapshot(at('10:01:20'));
        expect(snapshot.windowOkChecks).toBe(2);
        expect(snapshot.windowDownChecks).toBe(1);
        expect(snapshot.windowChecks).toBe(3);
    });

    it('cubos anteriores a la separación quedan sin clasificar, no repartidos', () => {
        const dir = mkdtempSync(join(tmpdir(), 'gerarai-status-'));
        const file = join(dir, 'history.json');
        writeFileSync(file, JSON.stringify({
            since: '2026-12-01T10:00:00.000Z',
            checkedAt: '2026-12-19T10:00:00.000Z',
            checks: 100,
            okChecks: 69,
            buckets: [{ hour: '2026-12-19T09:00:00.000Z', ok: 69, degraded: 31, down: 0 }],
            transitions: [{ status: 'ok', at: '2026-12-19T10:00:00.000Z' }],
        }));
        const snapshot = new BackendStatusHistory(file).snapshot(new Date('2026-12-19T10:00:00Z'));
        expect(snapshot.windowChecks).toBe(100);
        expect(snapshot.windowUnclassifiedDegradedChecks).toBe(31);
        expect(snapshot.windowProviderChecks).toBe(0);
        expect(snapshot.windowServiceDegradedChecks).toBe(0);
        expect(snapshot.windowDegradedChecks).toBe(31);
    });
});

import { describe, expect, it } from 'vitest';
import type { Alert } from '@/lib/actions/alerts.actions';
import { alertOrigin, alertOriginCounts, filterAlerts, groupAlertEntries, groupRuleCount, groupTypeCounts, hasFiredEver, isCurrentlyTriggeredAlert, matchesTickerQuery, presentAlertTypes, sortFiredFirst } from '@/lib/alerts/list-view';

const make = (id: string, symbol: string, overrides: Partial<Alert> = {}): Alert => ({
    _id: id, symbol, type: 'price_above', condition: { operator: '>', value: 1 }, isActive: true,
    createdAt: '2026-10-01T00:00:00Z', updatedAt: '2026-10-01T00:00:00Z', channels: ['in_app'], triggerCount: 0, ...overrides,
});
const never = () => false;

describe('sortFiredFirst', () => {
    it('pone las disparadas primero, la más reciente arriba, y conserva el orden del resto', () => {
        const list = [
            make('a', 'A'),
            make('b', 'B', { lastTriggered: '2026-11-01T00:00:00Z' }),
            make('c', 'C'),
            make('d', 'D', { lastTriggered: '2026-11-20T00:00:00Z' }),
        ];
        expect(sortFiredFirst(list).map((alert) => alert._id)).toEqual(['d', 'b', 'a', 'c']);
    });
    it('las silenciadas bajan al final aunque hayan disparado hace poco', () => {
        const list = [
            make('a', 'A', { lastTriggered: '2026-11-20T00:00:00Z' }),
            make('b', 'B'),
            make('c', 'C', { lastTriggered: '2026-11-01T00:00:00Z' }),
        ];
        const snoozed = (alert: Alert) => alert._id === 'a';
        expect(sortFiredFirst(list, snoozed).map((alert) => alert._id)).toEqual(['c', 'b', 'a']);
    });
    it('no muta la lista recibida', () => {
        const list = [make('a', 'A'), make('b', 'B', { lastTriggered: '2026-11-01T00:00:00Z' })];
        sortFiredFirst(list);
        expect(list.map((alert) => alert._id)).toEqual(['a', 'b']);
    });
});

describe('matchesTickerQuery', () => {
    it('mismo criterio en reglas y bandeja: subcadena sin mayúsculas, vacío coincide todo', () => {
        expect(matchesTickerQuery('NVDA', ' nvd ')).toBe(true);
        expect(matchesTickerQuery('SAN.MC', 'san')).toBe(true);
        expect(matchesTickerQuery('AAPL', 'NVDA')).toBe(false);
        expect(matchesTickerQuery('AAPL', '')).toBe(true);
        expect(matchesTickerQuery(null, '')).toBe(true);
        // Un aviso sin ticker (resumen/cartera) no es de ningún valor buscado.
        expect(matchesTickerQuery(null, 'NVDA')).toBe(false);
        expect(matchesTickerQuery(undefined, 'NVDA')).toBe(false);
    });
});

describe('filterAlerts', () => {
    const list = [
        make('a', 'BKNG'),
        make('b', 'AAPL', { lastTriggered: '2026-11-01T00:00:00Z', type: 'news' }),
        make('c', 'MSFT', { snoozedUntil: '2099-01-01T00:00:00Z' }),
        make('d', 'bkng2', { ruleType: 'thesis_invalidation' }),
    ];
    const ids = (filter: Parameters<typeof filterAlerts>[1], query = '', snoozed = (alert: Alert) => alert._id === 'c') =>
        filterAlerts(list, filter, query, snoozed).map((alert) => alert._id);
    it('todas, disparadas, silenciadas y por tipo', () => {
        expect(ids('all')).toEqual(['a', 'b', 'c', 'd']);
        expect(ids('fired')).toEqual(['b']);
        expect(ids('snoozed')).toEqual(['c']);
        expect(ids('news')).toEqual(['b']);
        expect(ids('thesis_invalidation')).toEqual(['d']);
    });
    it('«sin disparar nunca» es el complemento de disparadas', () => {
        expect(ids('never_fired')).toEqual(['a', 'c', 'd']);
    });
    it('la búsqueda por ticker es por subcadena sin distinguir mayúsculas y se combina con el filtro', () => {
        expect(ids('all', ' bkn ')).toEqual(['a', 'd']);
        expect(ids('thesis_invalidation', 'bkng')).toEqual(['d']);
        expect(ids('fired', 'bkng')).toEqual([]);
    });
});

describe('groupAlertEntries', () => {
    it('agrupa solo cuando un valor tiene 2 o más reglas distintas y respeta el orden de la primera', () => {
        // Las dos BKNG difieren en el valor de la condición: son reglas
        // distintas, no copias idénticas (esas se pliegan antes, ver abajo).
        const entries = groupAlertEntries([
            make('1', 'BKNG'),
            make('2', 'AAPL'),
            make('3', 'BKNG', { condition: { operator: '>', value: 2 } }),
        ]);
        expect(entries.map((entry) => entry.kind)).toEqual(['group', 'single']);
        const group = entries[0];
        expect(group.kind === 'group' && group.alerts.map(({ alert }) => alert._id)).toEqual(['1', '3']);
        expect(entries[1].kind === 'single' && entries[1].alert._id).toBe('2');
    });

    it('pliega las reglas idénticas en una sola fila con su recuento de duplicadas', () => {
        const entries = groupAlertEntries([make('1', 'BKNG'), make('2', 'BKNG'), make('3', 'AAPL')]);
        expect(entries.map((entry) => entry.kind)).toEqual(['single', 'single']);
        const first = entries[0];
        expect(first.kind === 'single' && first.alert._id).toBe('1');
        expect(first.kind === 'single' && first.duplicates).toBe(1);
        expect(entries[1].kind === 'single' && entries[1].duplicates).toBe(0);
    });

    it('no pliega una activa con su copia silenciada, pausada o de otro canal', () => {
        // Plegarlas dejaba la copia oculta disparando tras pausar la visible.
        const entries = groupAlertEntries([
            make('1', 'BKNG'),
            make('2', 'BKNG', { snoozedUntil: '2099-01-01T00:00:00Z' }),
            make('3', 'BKNG', { isActive: false }),
            make('4', 'BKNG', { channels: ['email'] }),
        ]);
        const group = entries[0];
        expect(group.kind === 'group' && group.alerts.map(({ alert }) => alert._id)).toEqual(['1', '2', '3', '4']);
        expect(group.kind === 'group' && group.alerts.every(({ duplicates }) => duplicates === 0)).toBe(true);
    });

    it('el recuento del grupo suma las copias plegadas', () => {
        const entries = groupAlertEntries([
            make('1', 'BKNG'),
            make('2', 'BKNG'),
            make('3', 'BKNG', { condition: { operator: '>', value: 2 } }),
        ]);
        expect(entries).toHaveLength(1);
        const group = entries[0];
        expect(group.kind).toBe('group');
        if (group.kind === 'group') {
            expect(group.alerts.map(({ alert }) => alert._id)).toEqual(['1', '3']);
            expect(group.alerts.map(({ duplicates }) => duplicates)).toEqual([1, 0]);
            expect(groupRuleCount(group)).toBe(3);
        }
    });
});

describe('presentAlertTypes, histórico y estado actual', () => {
    it('lista solo los tipos presentes, en orden estable, y la invalidación aparte', () => {
        const kinds = presentAlertTypes([
            make('1', 'A', { type: 'earnings' }),
            make('2', 'B', { type: 'price_above' }),
            make('3', 'C', { ruleType: 'thesis_invalidation' }),
        ]);
        expect(kinds).toEqual(['price_above', 'earnings', 'thesis_invalidation']);
    });
    it('histórico = tiene lastTriggered, aunque ya no esté disparada', () => {
        expect(hasFiredEver(make('1', 'A'))).toBe(false);
        expect(hasFiredEver(make('1', 'A', { lastTriggered: '2026-11-01T00:00:00Z' }))).toBe(true);
        expect(filterAlerts([make('1', 'A')], 'all', '', never)).toHaveLength(1);
    });
    it('actual = disparó en la última evaluación y sigue activa, no el histórico', () => {
        const historica = make('1', 'A', {
            lastTriggered: '2026-11-01T00:00:00Z', lastResultStatus: 'evaluated',
        });
        expect(hasFiredEver(historica)).toBe(true);
        expect(isCurrentlyTriggeredAlert(historica)).toBe(false);
        expect(isCurrentlyTriggeredAlert(make('2', 'B', {
            lastTriggered: '2026-12-01T00:00:00Z', lastResultStatus: 'triggered',
        }))).toBe(true);
        // Pausada o sin marca de la última pasada: no se afirma actual.
        expect(isCurrentlyTriggeredAlert(make('3', 'C', {
            isActive: false, lastResultStatus: 'triggered',
        }))).toBe(false);
        expect(isCurrentlyTriggeredAlert(make('4', 'D', {
            lastTriggered: '2026-12-01T00:00:00Z',
        }))).toBe(false);
    });
});

describe('reglas agrupadas legibles (c7)', () => {
    it('el mismo valor con distinta caja es un solo grupo', () => {
        const entries = groupAlertEntries([
            make('1', 'nvda'),
            make('2', 'NVDA', { condition: { operator: '>', value: 2 } }),
            make('3', ' NVDA ', { type: 'news' }),
        ]);
        expect(entries).toHaveLength(1);
        const group = entries[0];
        expect(group.kind).toBe('group');
        if (group.kind === 'group') {
            expect(group.symbol).toBe('NVDA');
            expect(groupTypeCounts(group)).toEqual([
                { kind: 'price_above', count: 2 },
                { kind: 'news', count: 1 },
            ]);
        }
    });
});

describe('origen de la regla (741 reglas: propias frente a automáticas)', () => {
    const list = [
        make('mine', 'NVDA', { source: 'user' }),
        make('thesis', 'ASTS', { source: 'thesis', ruleType: 'thesis_invalidation' }),
        make('auto', 'MSFT', { source: 'watchlist' }),
        make('legacy', 'AAPL'),
        make('legacy-thesis', 'BKNG', { ruleType: 'thesis_invalidation' }),
    ];
    it('clasifica por metadata.source y no inventa origen en heredadas', () => {
        expect(list.map(alertOrigin)).toEqual(['mine', 'automatic', 'automatic', 'unknown', 'automatic']);
        expect(alertOriginCounts(list)).toEqual({ mine: 1, automatic: 3, unknown: 1 });
    });
    it('filtra tuyas y automáticas sin colar las heredadas en ninguna', () => {
        expect(filterAlerts(list, 'mine', '', never).map((a) => a._id)).toEqual(['mine']);
        expect(filterAlerts(list, 'automatic', '', never).map((a) => a._id))
            .toEqual(['thesis', 'auto', 'legacy-thesis']);
    });
    it('entre nunca disparadas las propias van antes que las automáticas genéricas', () => {
        const ordered = sortFiredFirst([
            make('auto1', 'A', { source: 'thesis' }),
            make('mine1', 'B', { source: 'user' }),
            make('legacy1', 'C'),
            make('auto-fired', 'D', { source: 'thesis', lastTriggered: '2026-11-01T00:00:00Z' }),
        ]);
        expect(ordered.map((a) => a._id)).toEqual(['auto-fired', 'mine1', 'legacy1', 'auto1']);
    });
});

describe('reglas 729: dedupe, prioridad y contadores honestos', () => {
    it('las copias plegadas viajan con la entrada: lote y contador cuentan reglas reales', async () => {
        const { entryRules, dedupeIdenticalAlerts } = await import('@/lib/alerts/list-view');
        const entries = groupAlertEntries([
            make('1', 'BKNG'), make('2', 'BKNG'),
            make('3', 'BKNG', { condition: { operator: '>', value: 2 } }),
            make('4', 'BKNG', { condition: { operator: '>', value: 2 } }),
        ]);
        expect(entries).toHaveLength(1);
        const group = entries[0];
        expect(group.kind).toBe('group');
        if (group.kind === 'group') {
            expect(groupRuleCount(group)).toBe(4);
            expect(entryRules(group).map((a) => a._id).sort()).toEqual(['1', '2', '3', '4']);
        }
        const deduped = dedupeIdenticalAlerts([make('1', 'BKNG'), make('2', 'BKNG')]);
        expect(deduped[0].duplicates).toBe(1);
        expect(deduped[0].duplicateAlerts?.map((a) => a._id)).toEqual(['2']);
    });

    it('el representante plegado es el disparado, no la primera copia', () => {
        const entries = groupAlertEntries([
            make('never', 'BKNG'),
            make('fired', 'BKNG', { lastTriggered: '2026-12-01T00:00:00Z' }),
        ]);
        const first = entries[0];
        expect(first.kind === 'single' && first.alert._id).toBe('fired');
        expect(first.kind === 'single' && first.duplicateAlerts?.map((a) => a._id)).toEqual(['never']);
    });

    it('identidad normaliza caja, espacios, canales repetidos e instante', () => {
        const entries = groupAlertEntries([
            make('1', 'bkng', { name: 'Precio  objetivo', channels: ['in_app', 'email', 'email'] }),
            make('2', 'BKNG', { name: ' precio objetivo ', channels: ['email', 'in_app'] }),
        ]);
        expect(entries).toHaveLength(1);
        expect(entries[0].kind === 'single' && entries[0].duplicates).toBe(1);
    });

    it('SAN y SAN.MC agrupan como una empresa sin plegar cotizaciones', () => {
        const entries = groupAlertEntries([
            make('1', 'SAN'), make('2', 'SAN.MC', { condition: { operator: '>', value: 2 } }),
            make('3', 'BRK.B'), make('4', 'BRK.A', { condition: { operator: '>', value: 2 } }),
        ]);
        expect(entries.map((e) => e.kind)).toEqual(['group', 'single', 'single']);
        expect(entries[0].kind === 'group' && entries[0].symbol).toBe('SAN');
    });

    it('prioriza disparada ahora y manda pausadas/silenciadas al final', () => {
        const ordered = sortFiredFirst([
            make('paused-fired', 'A', { isActive: false, lastTriggered: '2026-12-10T00:00:00Z' }),
            make('historic', 'B', { lastTriggered: '2026-12-09T00:00:00Z', lastResultStatus: 'evaluated' }),
            make('now', 'C', { lastTriggered: '2026-12-01T00:00:00Z', lastResultStatus: 'triggered' }),
            make('mine-never', 'D', { source: 'user' }),
            make('auto-never', 'E', { source: 'thesis' }),
        ]);
        expect(ordered.map((a) => a._id)).toEqual(
            ['now', 'historic', 'mine-never', 'auto-never', 'paused-fired'],
        );
    });
});

describe('filtro accionables por defecto (730 automáticas)', () => {
    it('pliega automáticas no disparadas aunque su severidad configurada sea alta', () => {
        // La sincronización de tesis marca «high» en cada regla que crea:
        // si la severidad configurada bastara, las cientos de automáticas
        // volverían a saturar la vista por defecto sin haber disparado.
        const list = [
            make('mine', 'A', { source: 'user' }),
            make('unknown', 'B'),
            make('auto-noise', 'C', { source: 'thesis', severity: 'medium' }),
            make('auto-critical', 'D', { source: 'thesis', severity: 'critical', isActive: false }),
            make('auto-high', 'E', { source: 'thesis', severity: 'high' }),
            make('auto-fired', 'F', { source: 'thesis', severity: 'low', lastResultStatus: 'triggered' }),
            make('auto-high-fired', 'H', { source: 'thesis', severity: 'high', lastResultStatus: 'triggered' }),
            make('auto-old', 'G', { source: 'thesis', severity: 'low', lastTriggered: '2026-01-01T00:00:00Z' }),
        ];
        expect(filterAlerts(list, 'actionable', '', never).map((a) => a._id))
            .toEqual(['mine', 'unknown', 'auto-fired', 'auto-high-fired']);
        expect(filterAlerts(list, 'automatic', '', never)).toHaveLength(6);
        expect(filterAlerts(list, 'all', '', never)).toHaveLength(8);
        // Conteos que cuadran (re-test 2026-12-20: 732 reglas): ninguna
        // automática sin disparar ahora reaparece en Accionables, y
        // accionables + automáticas plegadas = todas.
        const actionable = filterAlerts(list, 'actionable', '', never);
        const foldedAutomatic = filterAlerts(list, 'automatic', '', never)
            .filter((a) => !actionable.some((b) => b._id === a._id));
        expect(actionable.length + foldedAutomatic.length).toBe(list.length);
        expect(foldedAutomatic.map((a) => a._id).sort())
            .toEqual(['auto-critical', 'auto-high', 'auto-noise', 'auto-old']);
    });
});

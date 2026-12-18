// Guard: la cola de alertas de Inicio es la cola de la bandeja — mismo
// criterio, mismo orden, mismo head y titular incluido — y el contador
// que la acompaña es el canónico compartido con campana y bandeja.
// Antes Inicio filtraba lo no publicable, reordenaba plano (sin la
// agrupación que pinta /alerts), elegía el titular por ventana de 24 h
// sin pendientes de titular y lo excluía de la tarjeta: la cola no
// coincidía con la bandeja aunque la cifra ya fuera la canónica.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { alertInboxQueue, groupTriggeredAlerts, needsHeadlineReview, pickTodayTriggeredAlert } from '../lib/alerts/triggered-groups.ts';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { badgeLabel, pendingReviewCount } from '../lib/alerts/badge.ts';

const NOW = Date.parse('2026-12-18T12:00:00Z');
const item = (id: number, over: Record<string, unknown> = {}) => ({
    id,
    title: `Aviso ${id}`,
    severity: 'high',
    status: 'open',
    alert_type: 'price_above',
    ticker: 'AAA',
    triggeredAt: '2026-12-18T10:00:00Z',
    createdAt: '2026-12-18T09:00:00Z',
    sourceUrl: null,
    eventForm: null,
    eventDate: null,
    ...over,
});

test('orden de Inicio = orden pintado en la bandeja, con varias empresas', () => {
    // La bandeja agrupa por empresa/familia: la media de AAA se lee tras
    // su crítica y antes que la alta de BBB. El orden plano anterior de
    // Inicio (crítica, alta, media) no era el de /alerts.
    const page = [
        item(1, { severity: 'critical', ticker: 'AAA' }),
        item(2, { severity: 'high', ticker: 'BBB', triggeredAt: '2026-12-18T11:00:00Z' }),
        item(3, { severity: 'medium', ticker: 'AAA', triggeredAt: '2026-12-18T11:30:00Z' }),
        item(4, { severity: 'high', ticker: 'CCC', triggeredAt: '2026-12-18T08:00:00Z' }),
    ];
    const bandeja = groupTriggeredAlerts(page, NOW).flatMap((group) => group.items.map((entry) => entry.id));
    assert.deepEqual(bandeja, [1, 3, 2, 4]);
    // La cola canónica no depende del orden en que llegue la muestra.
    const shuffled = [page[2], page[3], page[0], page[1]];
    assert.deepEqual(alertInboxQueue(shuffled, NOW).map((entry) => entry.id), bandeja);
    assert.deepEqual(alertInboxQueue(page, NOW, 3).map((entry) => entry.id), [1, 3, 2]);
});

test('el titular es el head de la bandeja y la cola lo incluye', () => {
    const queue = alertInboxQueue([
        item(2, { severity: 'high', ticker: 'BBB', triggeredAt: '2026-12-18T11:00:00Z' }),
        item(1, { severity: 'critical', ticker: 'AAA' }),
        item(3, { severity: 'high', ticker: 'CCC', triggeredAt: '2026-12-18T09:00:00Z' }),
    ], NOW);
    const picked = pickTodayTriggeredAlert(queue, NOW);
    assert.equal(picked.item?.id, queue[0].id);
    assert.equal(queue.slice(0, 3)[0].id, picked.item?.id);
});

test('con recientes el titular pertenece al conjunto 24 h contado', () => {
    const queue = alertInboxQueue([
        item(2, { severity: 'high', ticker: 'BBB', triggeredAt: '2026-12-18T11:00:00Z' }),
        item(1, {
            severity: 'critical', ticker: 'AAA', alert_type: 'filing',
            eventForm: '8-K', sourceUrl: 'https://sec.gov/doc-aaa',
            triggeredAt: '2026-12-15T10:00:00Z', createdAt: '2026-12-15T09:00:00Z',
        }),
    ], NOW);
    const picked = pickTodayTriggeredAlert(queue, NOW);
    // La crítica anterior sigue en la cola de la tarjeta, pero el
    // titular junto al «1 en 24 h» es ese aviso reciente.
    assert.equal(queue[0].id, 1);
    assert.equal(picked.item?.id, 2);
    assert.equal(picked.recentCount, 1);
});

test('sin titular verificable ni enlace también encabeza, pendiente de revisión', () => {
    const pending = item(1, {
        severity: 'critical', ticker: 'DDD', alert_type: 'news_material_update',
        title: 'Aviso sin evidencia', sourceUrl: null, eventHeadline: null,
    });
    const queue = alertInboxQueue([
        item(2, { severity: 'low', ticker: 'EEE' }),
        pending,
    ], NOW);
    assert.deepEqual(queue.map((entry) => entry.id), [1, 2]);
    assert.equal(needsHeadlineReview(queue[0]), true);
    assert.equal(pickTodayTriggeredAlert(queue, NOW).item?.id, 1);
});

test('copias del mismo hecho se pliegan una vez y se declaran', () => {
    const filing = {
        severity: 'critical', ticker: 'AAA', alert_type: 'filing',
        eventForm: '8-K', sourceUrl: 'https://sec.gov/doc-aaa',
    };
    const queue = alertInboxQueue([
        item(1, filing),
        item(2, filing),
        item(3, { severity: 'high', ticker: 'BBB' }),
    ], NOW);
    assert.equal(queue.length, 2);
    assert.ok(((queue[0] as { groupedCount?: number }).groupedCount ?? 0) >= 1);
});

test('a igualdad total manda el orden prioritario, no el alfabeto', () => {
    // Misma severidad y hora en dos empresas: el servidor desempata por
    // id descendente; agrupar no puede cambiar el head a AAA por clave.
    const queue = alertInboxQueue([
        item(8, { severity: 'medium', ticker: 'AAA' }),
        item(9, { severity: 'medium', ticker: 'BBB' }),
    ], NOW);
    assert.deepEqual(queue.map((entry) => entry.id), [9, 8]);
    assert.equal(pickTodayTriggeredAlert(queue, NOW).item?.id, 9);
});

test('contador canónico: crítica+alta, el mismo en Inicio, campana y bandeja', () => {
    const count = { open: 10, critical: 2, high: 3, medium: 4, low: 1, info: 0 };
    assert.equal(pendingReviewCount(count), 5);
    assert.equal(badgeLabel(count), '5');
});

test('Inicio consume la cola canónica sin excluir el titular ni filtrar publicables', () => {
    const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
    assert.ok(home.includes('const queueTriggered = alertInboxQueue(triggeredAlerts'));
    assert.ok(home.includes('const cardTriggered = queueTriggered.slice(0, 3);'));
    assert.ok(home.includes('pendingReviewCount(alertOpenCount)'));
    assert.ok(!home.includes('alertCardIsPublishable'));
    assert.ok(!home.includes('todayAlertShown'));
    // La bandeja pinta sus tarjetas agrupadas: ese es el orden que la
    // cola canónica aplana para Inicio.
    const bandeja = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');
    assert.ok(bandeja.includes('groupTriggeredAlerts(triggeredView.visible)'));
    // La página que viaja a Inicio es la primera de la bandeja y su
    // contador sale de la misma proyección que las filas.
    const route = readFileSync('app/api/home/alerts/route.ts', 'utf8');
    assert.ok(route.includes('getAlertInbox(0, true)'));
    assert.ok(route.includes('openCount: inbox.page.openCount'));
});

test('el orden por peso se explica en Inicio con la misma etiqueta que la bandeja', () => {
    const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');
    // Nota de orden compartida y peso por tarjeta/titular: sin ellos la
    // cola de Inicio se leía desordenada frente a /alerts y Cartera.
    assert.ok(home.includes("t('alerts.triggered.orderNote')"));
    assert.ok(home.includes("t('alerts.triggered.groupWeight'"));
    // El recorte de cartera ordena por peso (topHoldingsByWeight), no
    // por |G/P %|, y el conteo de 24 h solo es exacto sin recorte.
    assert.ok(home.includes('topHoldingsByWeight(portfolioSummary.holdings, 4)'));
    assert.ok(home.includes('alertsQueueTruncated'));
    assert.ok(home.includes("'home.changes.alerts24hAtLeast'"));
});

test('agrupar respeta la banda y el titular abierto pertenece al conjunto 24 h', () => {
    const queue = alertInboxQueue([
        item(1, { severity: 'critical', ticker: 'PESADA', status: 'acknowledged', portfolioWeightPct: 60, triggeredAt: '2026-12-18T11:00:00Z' }),
        item(2, { severity: 'high', ticker: 'LIGERA', portfolioWeightPct: 1, triggeredAt: '2026-12-18T09:00:00Z' }),
    ], NOW);
    assert.deepEqual(queue.map((entry) => entry.id), [2, 1]);
    const picked = pickTodayTriggeredAlert(queue, NOW);
    assert.equal(picked.item?.id, 2);
    assert.equal(picked.recentCount, 2);
});

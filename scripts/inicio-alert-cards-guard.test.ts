// Guard: las tarjetas de alertas de Inicio no repiten la fecha del hecho si es
// la del día de entrega, solo marcan severidad alta/crítica y no ofrecen
// "Ver aviso original" en noticias (el titular ya enlaza a la fuente).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// @ts-expect-error TS5097: extensión explícita para node --experimental-strip-types.
import { displaySeverity, needsHeadlineReview } from '../lib/alerts/triggered-groups.ts';

const SRC = readFileSync('components/PersonalizedOverview.tsx', 'utf8');

test('fecha del hecho omitida cuando coincide con la de entrega', () => {
    assert.ok(SRC.includes('alertHeading(copy.heading, copy.dateSuffix, item.createdAt, locale)'));
});

test('el badge de severidad solo sale en alta o crítica', () => {
    assert.ok(SRC.includes('const severity = displaySeverity(item)'));
    assert.ok(SRC.includes("severity === 'critical' || severity === 'high'"));
});

test('ni la URL ni el nombre del medio confirman el titular en Inicio', () => {
    const news = { id: 1, alert_type: 'tracked_news', ticker: 'AAA', title: 'News about AAA: ',
        sourceUrl: 'https://example.test/nota', sourceName: 'Medio', severity: 'critical',
        triggeredAt: null, createdAt: '2026-12-14T11:00:00Z' };
    assert.equal(needsHeadlineReview(news), true);
    assert.equal(displaySeverity(news), 'medium');
    // Regla vigente (espejo del triaje del servidor): titular verificable =
    // >=3 palabras + fecha válida + URL de artículo; si no, degrada.
    assert.equal(displaySeverity({ ...news, publicSourceHeadline: 'Hecho relevante sobre resultados', triggeredAt: '2026-12-14T10:00:00Z' }), 'critical');
});

test('una invalidación de tesis se auto-evidencia como las reglas de precio', () => {
    // Espejo de alert_triage.effective_severity: la regla disparada es la
    // evidencia; sin ella la campana y la bandeja pintarían severidades
    // distintas para la misma tesis.
    const thesis = { id: 1, alert_type: 'thesis_invalidation', ticker: 'AAA',
        title: 'Revisión de tesis AAA', severity: 'high', sourceUrl: null,
        triggeredAt: '2026-12-14T10:00:00Z', createdAt: '2026-12-14T09:00:00Z' };
    assert.equal(displaySeverity(thesis), 'high');
    assert.equal(displaySeverity({ ...thesis, severity: 'critical', title: 'Revisión necesaria: cambio de tesis' }), 'medium');
});

test('las noticias no llevan el desplegable de aviso original', () => {
    assert.ok(SRC.includes("!item.alert_type.includes('news') && <details"));
});

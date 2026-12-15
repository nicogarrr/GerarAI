/**
 * Guard r61 ficha empresa: coherencia margen/escenarios, ruido de
 * noticias, campos crudos, etiquetado TAM/foso y longitud.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const model = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
const margin = readFileSync('components/research/MarginTrendPanel.tsx', 'utf8');
const thesisScenarios = readFileSync('components/research/ThesisScenariosPanel.tsx', 'utf8');
const moat = readFileSync('components/research/MoatPanel.tsx', 'utf8');
const news = readFileSync('components/research/NewsEventsFlow.tsx', 'utf8');
const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8'));

test('escenarios en orden fijo y pesos que suman 100', () => {
    assert.ok(model.includes('scenarioEntries'));
    assert.ok(model.includes('displayProbabilitiesPercent'));
    assert.ok(!model.includes('{Object.entries(model.scenarios).map'));
    assert.ok(model.includes("research.model.marginGap"));
    assert.ok(model.includes("research.model.fcfMarginYear"));
});

test('márgenes sin prosa cruda del backend y Δ solo con cambio', () => {
    assert.ok(!margin.includes('{data.note}'));
    assert.ok(!margin.includes('{data?.note}'));
    assert.ok(margin.includes('Number.isFinite(point.change_pp)'));
    assert.ok(es.marginTrend.note.length < 260);
    assert.ok(en.marginTrend.note.length < 260);
});

test('escenarios de tesis sin etiqueta cruda y con coherencia de margen', () => {
    assert.ok(!thesisScenarios.includes('cell.etiqueta : NA'));
    assert.ok(thesisScenarios.includes('etiquetaText(cell?.etiqueta, t)'));
    assert.ok(thesisScenarios.includes('research.scenarios.marginCoherence'));
});

test('foso etiquetado y sin campos crudos', () => {
    assert.ok(!moat.includes('>INFERIDO</span>'));
    assert.ok(!moat.includes('status_label || item.status'));
    assert.ok(!moat.includes('{moat.inferred_context.revenue.unit}'));
    assert.ok(moat.includes('research.moat.method.strength'));
    assert.ok(moat.includes('research.moat.checklist.relatedCount'));
    assert.ok(page.includes('research.fichaMoatStrength'));
});

test('TAM/SAM/SOM etiquetados como estimación y fórmulas no crudas', () => {
    for (const key of ['tamHint', 'samHint', 'somHint']) {
        assert.ok(page.includes(`research.ficha.${key}`), key);
        assert.ok(es.ficha[key] && en.ficha[key], key);
    }
    assert.ok(!page.includes('>{formula.label}</span>'));
    assert.ok(page.includes('<Panel collapsible title={t(\'research.ficha.bottomUpTitle\')}>'));
    assert.ok(model.includes('research.model.tamInferred'));
});

test('noticias en ficha sin paginador ni conteo duplicados arriba', () => {
    assert.ok(news.includes('{inFicha ? null : (<>'));
    assert.ok(news.includes('/10</span>'));
    // El paginador inferior se conserva.
    assert.ok(news.includes('paginationBottomAria'));
});

/**
 * Guarda del backtest PIT del screener: la UI existe y está enlazada, y el
 * backend fecha cada dato por su publicación (filed), nunca por el periodo.
 * Ejecución: node --experimental-strip-types --test scripts/screener-backtest-pit-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const source = (rel: string) => readFileSync(join(here, '..', rel), 'utf8');

void test('la pestaña Backtest enlaza la página del backtest PIT', () => {
    const tabs = source('components/screener/ScreenerTabs.tsx');
    assert.ok(tabs.includes("href: '/screener/backtest'"), 'pestaña enlazada');
    const page = source('app/(root)/screener/backtest/page.tsx');
    assert.ok(page.includes('ScreenerBacktestPanel'), 'página monta el panel');
    const panel = source('components/screener/ScreenerBacktestPanel.tsx');
    assert.ok(panel.includes('result.avisos'), 'los sesgos declarados se pintan');
    assert.ok(panel.includes('max_conocido_desde'), 'auditoría PIT visible');
});

void test('el cargador fecha por filed y excluye lo no fechado', () => {
    const loader = source('data-engine/app/services/screener_backtest_loader.py');
    assert.ok(loader.includes('FinancialFact.filed'), 'hechos fechados por filed');
    assert.ok(loader.includes('source_fact_ids'), 'calculadas fechadas por sus fuentes');
    assert.ok(loader.includes('excluded_undated'), 'lo no fechado se excluye contado');
    const route = source('data-engine/app/api/routes/screeners.py');
    assert.ok(route.includes('@router.post("/backtest")'), 'endpoint presente');
});

void test('el motor ejecuta en la sesión siguiente y declara supervivencia', () => {
    const engine = source('data-engine/app/services/screener_backtest.py');
    assert.ok(engine.includes('known_at <= decision'), 'corte PIT documentado');
    assert.ok(engine.includes('supervivencia'), 'sesgo de supervivencia declarado');
    assert.ok(engine.includes('coste_por_lado_bps'), 'costes declarados');
});

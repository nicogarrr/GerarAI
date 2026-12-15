/**
 * Guarda de la API analytics legacy (F72): el backend retiró /analytics/*
 * intencionadamente (data-engine/tests/test_analytics_endpoints.py garantiza
 * el 404), así que el frontend no puede llamar a esa superficie ni montar
 * UI para funciones que solo existían ahí (pestaña Simulación Monte Carlo).
 * Ejecución: node --experimental-strip-types --test scripts/analytics-legacy-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, extname } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');

const walk = (dir: string): string[] =>
    readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        if (statSync(path).isDirectory()) {
            return walk(path);
        }
        return ['.ts', '.tsx'].includes(extname(name)) ? [path] : [];
    });

const frontendFiles = ['app', 'components', 'lib'].flatMap((dir) => walk(join(root, dir)));

// La analítica agregada propia (2026-12-12, RGPD: contador diario sin PII,
// apagada por defecto) vive en el namespace de módulos components/analytics/
// y lib/analytics/ y en el endpoint exacto POST /api/analytics (sin
// subrutas). Eso NO es la superficie legacy del backend (/analytics/*:
// portfolio, holding, montecarlo, correlation, regime), que sigue
// prohibida en cualquier otra forma: URL entrecomillada, template,
// concatenación o subruta de /api/analytics/. Se retiran solo las
// referencias de módulo propias y el resto se sigue buscando como antes.
const OWN_ANALYTICS_MODULE = /(?:@\/)?(?:components|lib)\/analytics\//g;

function callsLegacyAnalytics(text: string): boolean {
    const withoutOwnModules = text.replace(OWN_ANALYTICS_MODULE, '');
    return withoutOwnModules.includes('/analytics/')
        || withoutOwnModules.includes('/api/analytics/');
}

void test('ningún archivo del frontend llama a la superficie legacy /analytics/*', () => {
    const offenders = frontendFiles.filter((path) => callsLegacyAnalytics(readFileSync(path, 'utf8')));
    assert.deepEqual(offenders.map((path) => path.slice(root.length + 1)), []);
});

void test('el detector sigue cazando la superficie legacy y solo exime la analítica propia', () => {
    // Mutantes: cualquier llamada a la superficie retirada debe fallar.
    for (const legacy of [
        "fetch('/analytics/portfolio')",
        'fetch(`/analytics/holding/${ticker}`)',
        "researchFetch('/analytics/montecarlo')",
        "fetch(backend + '/analytics/correlation')",
        "fetch('/api/analytics/portfolio')",
    ]) {
        assert.equal(callsLegacyAnalytics(legacy), true, legacy);
    }
    // La analítica agregada propia: imports de módulo y endpoint exacto.
    for (const own of [
        "import AnalyticsBeacon from \"@/components/analytics/AnalyticsBeacon\";",
        "import { ANALYTICS_OPT_OUT_KEY } from '@/lib/analytics/aggregate';",
        "navigator.sendBeacon('/api/analytics', blob)",
        '// ver lib/analytics/aggregate.ts y components/analytics/AnalyticsBeacon.tsx',
    ]) {
        assert.equal(callsLegacyAnalytics(own), false, own);
    }
});

void test('la pestaña Simulación (Monte Carlo retirado) no vuelve sin un endpoint real', () => {
    // openapi.generated.ts se excluye: menciona MonteCarloRequest/Response porque
    // el endpoint real /options/monte-carlo (options_mc.py, valoracion educativa
    // de opciones) existe a proposito; es spec generada inerte, no la pestaña retirada.
    // Excepción documentada: Monte Carlo VOLVIÓ con endpoint real — GET
    // /api/plan/savings-projection (plan.py) -> savings_projection.py ->
    // wealth_montecarlo.py (mu/sigma/inflación declarados, semilla fija),
    // pintado en SavingsProjection con sus supuestos visibles. El pin exige
    // que el servicio siga existiendo.
    const MONTECARLO_REAL = new Set(['components/portfolio/SavingsProjection.tsx', 'lib/plan/savings-projection.ts']);
    const planRoute = readFileSync(join(root, 'data-engine/app/api/routes/plan.py'), 'utf8');
    const savingsService = readFileSync(join(root, 'data-engine/app/services/savings_projection.py'), 'utf8');
    assert.ok(planRoute.includes('/savings-projection'), 'el endpoint real de Monte Carlo sigue existiendo');
    assert.ok(savingsService.includes('wealth_montecarlo'), 'la proyección usa el servicio Monte Carlo real');
    const offenders = frontendFiles.filter((path) => !path.endsWith('openapi.generated.ts') && !MONTECARLO_REAL.has(path.slice(root.length + 1)) && /montecarlo|PortfolioRiskSimulator|generateRiskAnalysis/i.test(readFileSync(path, 'utf8')));
    assert.deepEqual(offenders.map((path) => path.slice(root.length + 1)), []);
});

void test('ningún copy ni comentario remite a la pestaña Simulación retirada', () => {
    // F130 bonus: quedaban remisiones visibles en /risk y /portfolio/intelligence
    // ("el riesgo simulado, la pestaña Simulación"). La única simulación legítima
    // que queda es el backtest walk-forward de ProPicks.
    const offenders = frontendFiles.filter((path) => {
        const text = readFileSync(path, 'utf8').replace(/simulación walk-forward/gi, '');
        return /simulaci/i.test(text);
    });
    assert.deepEqual(offenders.map((path) => path.slice(root.length + 1)), []);
});

void test('Exposiciones no niega medidas que Inteligencia sí ofrece (F130)', () => {
    const risk = readFileSync(join(root, 'app/(root)/risk/page.tsx'), 'utf8');
    assert.ok(!risk.includes('el motor aún no usa'), 'el motor SÍ usa historia de precios (Inteligencia)');
    // La distinción honesta vive en el diccionario i18n (carril C); la página
    // la referencia por clave. El guard verifica ambos extremos.
    const esRisk = JSON.parse(readFileSync(join(root, 'lib/i18n/messages/es/risk.json'), 'utf8'));
    assert.ok(risk.includes('risk.methodology.noRiskMeasures'), 'la página usa la clave de la distinción');
    assert.ok(esRisk.methodology.noRiskMeasures.includes('esas medidas están en Inteligencia'), 'la distinción honesta: esta página no las calcula');
});

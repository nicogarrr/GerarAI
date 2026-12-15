/**
 * Quick win UX 2: los muros de metodología (/propicks, /risk, backtesting)
 * quedan colapsados en un desplegable nativo, cerrado por defecto en todos
 * los viewports; el cliente solo resuelve el texto traducido.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
// Los textos de Pro Picks viven en el diccionario es (i18n): se comprueban junto al código.
const ES_PROPICKS_JSON = readFileSync('lib/i18n/messages/es/propicks.json', 'utf8');

const disclosure = readFileSync('components/ui/methodology-disclosure.tsx', 'utf8');
const propicks = (readFileSync('app/(root)/propicks/page.tsx', 'utf8') + ES_PROPICKS_JSON);
const risk = readFileSync('app/(root)/risk/page.tsx', 'utf8');
// Las cadenas visibles de /risk viven en el diccionario i18n (carril C); la
// página las referencia por clave. El guard verifica ambos extremos.
const esRisk = JSON.parse(readFileSync('lib/i18n/messages/es/risk.json', 'utf8'));
const walkforward = (readFileSync('components/proPicks/WalkForwardResults.tsx', 'utf8') + ES_PROPICKS_JSON);

test('el desplegable es nativo, sin estado de apertura JS y cerrado por defecto', () => {
    assert.doesNotMatch(disclosure, /useState|useReducer|onClick|onToggle|onKeyDown/, 'la apertura es nativa, no controlada por JS');
    assert.ok(disclosure.includes("title ?? t('ui.methodologyDisclosure')"));
    for (const [locale, expected] of [['es', 'Metodología y límites'], ['en', 'Methodology and limits']]) {
        assert.equal(JSON.parse(readFileSync(`lib/i18n/messages/${locale}/ui.json`, 'utf8')).methodologyDisclosure, expected);
    }
    // Contrato vigente (confirmado deliberado, #9212/#9213): el pliegue es
    // por NIVEL, no por viewport — cerrado en principiante e intermedio,
    // abierto en experto; el fallback sin nivel es Simple.
    assert.match(disclosure, /<details open=\{mode === 'avanzado'\} className="group /);
    assert.match(disclosure, /<summary /);
    const experienceMode = readFileSync('lib/ui/experience-mode.ts', 'utf8');
    assert.match(experienceMode, /DEFAULT_EXPERIENCE_MODE: ExperienceMode = 'principiante'/, 'el fallback sin nivel es Simple (cerrado), nunca Experto');
    // Chevron rota solo cuando el details está abierto (group-open).
    assert.match(disclosure, /group-open:rotate-180/);
    // El icono de ayuda marca el patrón «?».
    // Icono vigente: Info (antes CircleHelp).
    assert.match(disclosure, /\bInfo\b/);
    assert.ok(!disclosure.includes('CircleHelp'), 'CircleHelp fue sustituido por Info');
});

test('propicks: explicación y metodología tras la (i) del título, copy íntegro', () => {
    // Orden 2026-12-13: la explicación va a la viñeta (i) junto al título y
    // no sale hasta clicar/tocar/ratón; sustituye al pliegue en cabecera.
    assert.match(propicks, /<InfoTip label=\{t\('propicks\.page\.title'\)\}>/);
    assert.match(propicks, /import \{ InfoTip \} from '@\/components\/ui\/info-tip';/);
    // El copy explicativo no se borra: se mueve dentro de la (i).
    assert.match(propicks, /El embudo v1 ordena por calidad y crecimiento/);
    assert.match(propicks, /baseline\s+walk-forward aparte/);
    // Y ya no es un párrafo suelto en la cabecera.
    assert.ok(!/<p className="mb-3 max-w-2xl/.test(propicks), 'queda el subtítulo suelto en la cabecera de propicks');
});

test('risk: orientación, alcance y límites tras la (i) del título', () => {
    // Orden 2026-12-13: explicación a la viñeta (i); sustituye subtítulo+pliegue.
    assert.match(risk, /<InfoTip label=\{t\('risk\.header\.title'\)\}>/);
    assert.match(risk, /risk\.header\.subtitle/);
    assert.ok(!/<p className="mt-2 max-w-2xl/.test(risk), 'queda el subtítulo suelto en risk');
    assert.match(esRisk.header.subtitle, /Pesos, concentración \(top 1 y top 5\)/);
    // El detalle (qué NO calcula + salidas) vive dentro del desplegable.
    assert.match(risk, /risk\.methodology\.noRiskMeasures/);
    assert.match(esRisk.methodology.noRiskMeasures, /Esta página no calcula volatilidad, drawdown ni VaR/);
});

test('portfolio Resumen: sin fila de enlaces de riesgo (viven en el menú lateral)', () => {
    const tabs = readFileSync('components/portfolio/PortfolioTabs.tsx', 'utf8');
    assert.ok(!tabs.includes('están fuera de la cartera: en su propia'), 'la app no se explica a sí misma en el banner');
    // Navegación única (2026-12-13): Inteligencia/Exposiciones/Estrés/What-If
    // son hijos de Cartera en el menú; el Resumen no los repite.
    assert.doesNotMatch(tabs, /portfolio\.tabs\.riskLinksTitle/);
    assert.doesNotMatch(tabs, /href="\/portfolio\/intelligence"/);
    assert.doesNotMatch(tabs, /href="\/risk"/);
});

test('risk: el kicker no duplica el H1', () => {
    // Kicker «Cartera · Exposiciones» + H1 «Exposiciones de cartera» decían lo
    // mismo dos veces seguidas; el kicker nombra solo la sección.
    assert.match(risk, /<p className="text-sm font-semibold uppercase text-teal-300">\{t\('risk\.header\.eyebrow'\)\}<\/p>/);
    assert.equal(esRisk.header.eyebrow, 'Cartera');
    assert.ok(!risk.includes('Cartera · Exposiciones') && !JSON.stringify(esRisk.header).includes('Cartera · Exposiciones'), 'kicker duplicado con el H1');
});

test('el backtesting colapsa su bloque Metodología', () => {
    assert.match(walkforward, /<MethodologyDisclosure title=\{t\('propicks\.walkForward\.methodologyTitle'\)\}>/);
    assert.match(walkforward, /"methodologyTitle": "Metodología del backtest"/);
    assert.match(walkforward, /Walk-forward mensual: cada corte usa únicamente precios de cierre anteriores/);
    // Sin cabecera duplicada del bloque antiguo.
    assert.ok(!/<h4 className="text-sm font-semibold text-gray-300">Metodología<\/h4>/.test(walkforward));
});

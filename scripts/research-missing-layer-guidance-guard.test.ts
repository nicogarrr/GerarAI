import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// @ts-expect-error TS5097
import { missingLayerAction, missingLayerLabel } from '../lib/research/missing-layer-guidance.ts';

const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

test('F305: cada capa faltante conocida orienta a su propio destino', () => {
    assert.deepEqual(missingLayerAction('KO', 'documents'), {
        href: '/research/KO?view=fuentes#documentos',
        label: 'Importa una fuente primaria',
    });
    assert.deepEqual(missingLayerAction('KO', 'financial_facts'), {
        href: '/research/KO?view=valoracion#financieros',
        label: 'Refresca los financieros',
    });
    assert.deepEqual(missingLayerAction('KO', 'thesis'), {
        href: '/research/KO#tesis-actual',
        label: 'Abre la tesis para generarla',
    });
    assert.deepEqual(missingLayerAction('KO', 'long_term_model'), {
        href: '/research/KO?view=valoracion#modelo',
        label: 'Genera el modelo',
    });
});

test('F305: una capa desconocida no inventa ruta ni oculta el código', () => {
    assert.equal(missingLayerAction('KO', 'capa_nueva'), null);
    assert.equal(missingLayerLabel('capa_nueva'), 'Capa nueva');
});

test('F305: los tickers con sufijo de mercado se codifican en la ruta', () => {
    assert.equal(missingLayerAction('SAN.MC', 'thesis')?.href, '/research/SAN.MC#tesis-actual');
});

test('F305: el aviso de la vista general enlaza capa a capa (no un solo enlace a documentos)', () => {
    assert.match(page, /const missing = snapshot\.research_health\.missing \?\? \[\]/);
    assert.match(page, /missing\.map\(\(layer\)[\s\S]*?missingLayerAction\(ticker, layer, t\)[\s\S]*?href=\{action\.href\}/);
    assert.match(page, /missingLayerAction\(ticker, layer, t\)/);
    assert.match(page, /missingLayerLabel\(layer, t\)/);
});

test('F309: los estados vacíos de financieros no mandan a importar documentos ni a botones retirados', () => {
    const panels = readFileSync('components/research/FactsPanels.tsx', 'utf8');
    const factTable = panels.slice(panels.indexOf('export function FactTable'));
    assert.doesNotMatch(factTable, /view=documents/);
    assert.doesNotMatch(factTable, /refreshLabel/);
    assert.match(factTable, /t\('research\.facts\.emptyDescription'\)/);
    const factsEs = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).facts;
    assert.match(factsEs.emptyDescription, /se traen del proveedor al actualizar los financieros/);
    const metrics = page.slice(page.indexOf('function MetricsGrid'), page.indexOf('function ValuationView'));
    assert.doesNotMatch(metrics, /view=documents/);
    assert.match(metrics, /t\('research\.ficha\.metricsEmptyDescription'\)/);
    const fichaEs = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).ficha;
    assert.match(fichaEs.metricsEmptyDescription, /si todavía no hay hechos, no hay métricas/);
    assert.doesNotMatch(fichaEs.metricsEmptyDescription, /fuente oficial/);
    assert.doesNotMatch(factTable, /fuente oficial/);
    assert.doesNotMatch(metrics, /fuente oficial/);
});

test('F309: sin botones de refresh por proveedor en la ficha (auditoria 5)', () => {
    assert.doesNotMatch(page, /refreshLabel=\{/);
    assert.doesNotMatch(page, /fichaRefreshFinancialsFmp|fichaRefreshEsef|fichaRefreshSec/);
});

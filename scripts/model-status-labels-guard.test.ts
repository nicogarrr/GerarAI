import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const panels = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
const risk = readFileSync('components/risk/RiskDashboardView.tsx', 'utf8');

test('F306: la cabecera del modelo distingue horizonte de proyección y traduce el estado', () => {
    // El texto vive en el diccionario (i18n): clave en el panel, redacción en es.json.
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).model;
    assert.match(panels, /ti\('research\.model\.horizon', \{ years: model\.horizon_years, status: translate\(MODEL_STATUS_LABELS, model\.status, ti, etiquetaValor\(model\.status, locale\)\) \}\)/);
    assert.equal(es.horizon, '{years} años de proyección · {status}');
    assert.doesNotMatch(panels, /\{model\.horizon_years\} años · \{model\.status\}/);
});

test('F306: el mapa cubre el catálogo cerrado de estados del servicio', () => {
    for (const status of ['ok', 'insufficient_data', 'missing_mandatory_drivers', 'preview_only']) {
        assert.match(panels, new RegExp(`${status}: '`), `falta etiqueta para ${status}`);
    }
});

test('F306: el pie distingue cobertura histórica y respeta la concordancia 1 año/N años', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).model;
    assert.match(panels, /model\.historical_review\.years_covered === 1 \? 'research\.model\.historyOne' : 'research\.model\.historyOther'/);
    assert.match(es.historyOne, /^Historial disponible: \{years\} año \(/);
    assert.match(es.historyOther, /^Historial disponible: \{years\} años \(/);
    assert.match(es.historyOther, /frente a los \{horizon\} años proyectados/);
    assert.doesNotMatch(panels, /El modelo cubre \{model\.historical_review\.years_covered\} años/);
});

test('F307: el estado sin alertas de /risk solo tranquiliza con estado ok y escribe «de la cartera»', () => {
    // Las cadenas visibles viven en el diccionario i18n (carril C); la vista
    // las referencia por clave. El guard verifica ambos extremos.
    const esAlerts = JSON.parse(readFileSync('lib/i18n/messages/es/risk.json', 'utf8')).alerts;
    assert.match(risk, /status === 'ok'\s*\?\s*t\('risk\.alerts\.emptyOk'\)/);
    assert.equal(esAlerts.emptyOk, 'Sin alertas de concentración o liquidez en los datos calculados.');
    assert.match(risk, /risk\.alerts\.emptyIncomplete/);
    assert.match(esAlerts.emptyIncomplete, /La cobertura incompleta no permite descartar alertas en el resto de la cartera/);
    assert.doesNotMatch(risk, /del cartera/);
    assert.ok(!JSON.stringify(esAlerts).includes('del cartera'), 'concordancia «de la cartera» en el diccionario');
});

test('F306: el pie no anuncia tokens internos del wire y el año ausente usa el marcador del modelo', () => {
    const es = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).model;
    const en = JSON.parse(readFileSync('lib/i18n/messages/en/research.json', 'utf8')).model;
    for (const msg of [es.historyOne, es.historyOther, en.historyOne, en.historyOther]) {
        // Lo no disponible se traduce (s/d, datos insuficientes): la frase no
        // puede anunciar los literales del catálogo interno como si el usuario
        // los viera tal cual.
        assert.doesNotMatch(msg, /unknown|insufficient_data/);
    }
    // Año ausente = marcador traducido (research.model.na), no guion suelto.
    assert.doesNotMatch(panels, /\?\? '—'/);
});

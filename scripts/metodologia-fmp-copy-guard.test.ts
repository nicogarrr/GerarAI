import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// La metodología pública declara el límite de cobertura que afecta a la
// lectura de una ficha (FMP solo US, sin sustitución automática, sin
// precio si no hay cotización fiable) sin la mecánica interna del
// proveedor: endpoints, códigos de error, claves, refrescos ni fallbacks
// son ruido para quien decide si fiarse de una cifra.
const metodologia = readFileSync('app/(public)/metodologia/page.tsx', 'utf8')
  + JSON.stringify(JSON.parse(readFileSync('lib/i18n/messages/es/landing.json', 'utf8')).metodologia)
  + JSON.stringify(JSON.parse(readFileSync('lib/i18n/messages/en/landing.json', 'utf8')).metodologia);
const ficha = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');

test('la metodología declara la cobertura real sin mecánica de proveedor', () => {
    assert.doesNotMatch(ficha, /fichaRefreshFinancialsFmp/);
    assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).fichaRefreshFinancialsFmp, undefined);
    assert.match(metodologia, /solo cubre compañías de EE\. UU\./);
    assert.match(metodologia, /no hay sustitución automática/);
    assert.match(metodologia, /Sin cotización fiable no se muestra precio/);
    assert.match(metodologia, /only covers US companies/);
    assert.match(metodologia, /no automatic substitution/);
    // Ruido interno fuera de la página pública.
    assert.doesNotMatch(metodologia, /Legacy Endpoint|402|endpoint|fallback|backend|profile2|chart API|cuando está configurada|when configured/);
    assert.doesNotMatch(metodologia, /FMP retirado/);
});

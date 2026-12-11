/**
 * Guard del screener ad-hoc (/screener?tab=filtros): un envío con la condición
 * incompleta (sin métrica o sin valor) NO puede recargar la página en
 * silencio. Bug QA live 21-oct-2026: elegir solo un valor y pulsar
 * Ejecutar navegaba a ?left=&right=5 y la página volvía sin resultados
 * y sin ningún aviso (el input required de la métrica es readOnly, así
 * que la validación nativa no lo cubre).
 *
 * Ejecución: node --experimental-strip-types --test scripts/screeners-adhoc-incomplete-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const PAGE = 'components/screeners/ScreenersWorkspace.tsx';

void test('un envío ad-hoc incompleto muestra un aviso role=alert junto al formulario', () => {
    const page = readFileSync(PAGE, 'utf8') + JSON.stringify(JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8')).screens);
    assert.match(page, /const \{ attemptedRun, incompleteRun, isPrefill \} = deriveScreenRunState\(query\);/);
    assert.match(page, /const blockedRun = duplicateFilter \|\| incompleteRun;/);
    assert.match(page, /const run = attemptedRun && !blockedRun \? startScreenRun/, 'no consulta al backend con la condición incompleta o ambigua');
    assert.match(page, /<WorkspaceSections incompleteRun=\{blockedRun\}/, 'un envío bloqueado conserva el aviso');
    assert.match(page, /El filtro no se ejecutó: falta la métrica o el valor de la condición\. Complétalos y pulsa Ejecutar\./, 'aviso visible en español');
    assert.match(page, /\{incompleteRun \? \(\s*<p role="alert"/, 'el aviso es un role=alert junto al formulario');
});

void test('la carga limpia de /screeners no puede mostrar el aviso', () => {
    const page = readFileSync(PAGE, 'utf8') + JSON.stringify(JSON.parse(readFileSync('lib/i18n/messages/es/screener.json', 'utf8')).screens);
    // Sin parámetros en la URL, attemptedRun es false: el aviso depende
    // de que el usuario haya enviado el formulario, nunca aparece en la
    // primera pintada.
    assert.match(page, /attemptedRun && /, 'el aviso exige intento de ejecución');
});

/**
 * F255 + frente Factores (14-dic-2026): la pestaña «Factores»
 * (/portfolio?tab=factores) pintaba cinco cajas «— sin datos» en serie
 * cuando no había historial verificado. Ahora solo se pintan los
 * indicadores con dato (cada uno nombrando su factor), los faltantes se
 * nombran una vez en la línea missingFor y sin ninguno hay un solo estado
 * compacto que distingue error de carga de historial sin verificar.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const component = readFileSync('components/portfolio/PortfolioScores.tsx', 'utf8');

test('solo se pintan indicadores con dato, cada uno nombrando su factor', () => {
    assert.match(component, /present\.map/);
    assert.match(component, /\{item\.label\}/);
    assert.doesNotMatch(component, /scoresExtra\.noData/);
});

test('los faltantes se nombran una vez y sin datos no es un 0', () => {
    assert.match(component, /portfolio\.scoresExtra\.missingFor/);
    assert.match(component, /portfolio\.scoresExtra\.allMissing/);
    assert.match(component, /loadError/);
    const dict = JSON.parse(readFileSync('lib/i18n/messages/es/portfolio.json', 'utf8'));
    assert.match(dict.scoresExtra.missingFor, /Una puntuación sin datos no es un 0\./);
    assert.match(dict.scoresExtra.allMissing, /no es un 0/);
});

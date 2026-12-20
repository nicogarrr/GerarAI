/**
 * Alertas: la URL de la lista y el enlace a la ficha codifican UNA vez.
 * La lista salía doble codificada (open=group%253A…) porque cada id se
 * codificaba y URLSearchParams recodificaba el %; un ?open=%zz
 * compartido lanzaba URIError al montar. Y «Ver investigación» usaba
 * encodeURIComponent crudo en vez de researchHref: un símbolo que ya
 * llegaba codificado (BRK%2FB) salía como BRK%252FB.
 * Ejecución: node --experimental-strip-types --test scripts/alertas-url-codificacion-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { parseAlertListUrlState, serializeAlertListUrlState } from '../lib/alerts/list-url-state.ts';

describe('estado de la lista de reglas en la URL', () => {
    it('codifica una sola vez y conserva el resto de parámetros tal cual', () => {
        const search = serializeAlertListUrlState('?symbol=BRK%2FB&expanded=1', {
            query: 'BRK/B', filter: 'fired',
            openRows: new Set(['a,b', 'c/d']),
            openGroups: new Set(['group:BRK/B']),
        });
        assert.equal(
            search,
            '?symbol=BRK%2FB&expanded=1&q=BRK%2FB&filter=fired&open=a%2Cb,c%2Fd&groups=group%3ABRK%2FB',
        );
        const parsed = parseAlertListUrlState(search);
        assert.equal(parsed.query, 'BRK/B');
        assert.equal(parsed.filter, 'fired');
        assert.deepEqual([...parsed.openRows], ['a,b', 'c/d']);
        assert.deepEqual([...parsed.openGroups], ['group:BRK/B']);
    });

    it('sigue leyendo los enlaces antiguos doble codificados', () => {
        const parsed = parseAlertListUrlState('?open=a%252Cb&groups=group%253ABRK%252FB');
        assert.deepEqual([...parsed.openRows], ['a,b']);
        assert.deepEqual([...parsed.openGroups], ['group:BRK/B']);
    });

    it('un % suelto en un enlace compartido no lanza ni inventa filas', () => {
        const parsed = parseAlertListUrlState('?q=%zz&open=%zz,%&groups=%2');
        assert.equal(parsed.query, '%zz');
        assert.deepEqual([...parsed.openRows], ['%zz', '%']);
        assert.deepEqual([...parsed.openGroups], ['%2']);
    });

    it('sin estado no deja parámetros vacíos y el defecto «actionable» se omite', () => {
        assert.equal(serializeAlertListUrlState('?q=x&open=a', {
            query: ' ', filter: 'actionable', openRows: new Set(), openGroups: new Set(),
        }), '');
        // «Todas» ya no es el defecto: viaja explícito o al recargar
        // volvería a «accionables» perdiendo la vista pedida.
        assert.equal(serializeAlertListUrlState('', {
            query: '', filter: 'all', openRows: new Set(), openGroups: new Set(),
        }), '?filter=all');
    });
});

describe('enlace a la ficha desde una regla', () => {
    it('AlertsManager usa researchHref, no encodeURIComponent crudo', () => {
        const source = readFileSync(
            new URL('../components/alerts/AlertsManager.tsx', import.meta.url), 'utf8');
        assert.match(source, /href=\{researchHref\(alert\.symbol\)\}/);
        assert.doesNotMatch(source, /\/research\/\$\{encodeURIComponent\(alert\.symbol\)\}/);
    });
});

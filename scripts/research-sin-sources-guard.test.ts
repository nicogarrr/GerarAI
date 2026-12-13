/**
 * /research/sources retirada (Nico, 2026-12-13: innecesaria): duplicaba el
 * inventario e importación de documentos que ya viven en la pestaña
 * Fuentes de cada ficha. Este guard fija que no vuelve ni la ruta ni sus
 * enlaces de menú/buscador, que el enlace viejo redirige a /research y
 * que Canales (retirada el mismo día) no reaparece en el catálogo.
 * Ejecución: node --experimental-strip-types --test scripts/research-sin-sources-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const read = (path: string) => readFileSync(path, 'utf8');

void test('la ruta /research/sources ya no existe', () => {
    assert.equal(existsSync('app/(root)/research/sources/page.tsx'), false);
});

void test('el enlace viejo redirige a Research', () => {
    assert.match(
        read('next.config.ts'),
        /source: '\/research\/sources', destination: '\/research', permanent: true/,
    );
});

void test('ningún menú, catálogo ni estado vacío enlaza a la ruta retirada', () => {
    for (const path of [
        'lib/constants.ts',
        'components/research/NewsEventsFlow.tsx',
        'app/(root)/research/[ticker]/page.tsx',
        'lib/i18n/route-areas.generated.ts',
    ]) {
        assert.doesNotMatch(read(path), /\/research\/sources/, path);
    }
    assert.doesNotMatch(read('lib/constants.ts'), /\/inversores\/canales/);
});

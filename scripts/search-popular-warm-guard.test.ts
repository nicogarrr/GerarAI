/**
 * Guardas del calentado de las populares del buscador (Ctrl+K).
 *
 * Informe QA 5-dic: en la pasada del 03-dic la primera apertura mostro
 * «Cargando acciones…» >12 s bajo carga alta: los datos solo se pedian al
 * abrir la paleta. Ahora se calientan con la intencion (pointerdown/focus)
 * y en cuanto el navegador queda libre.
 * Ejecución: node --experimental-strip-types --test scripts/search-popular-warm-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const source = (p: string): string => readFileSync(join(root, p), 'utf8');

describe('calentado de las populares del buscador', () => {
    const trigger = source('components/SearchCommand.tsx');
    const loader = source('lib/popular-stocks-loader.ts');

    it('el gatillo eager calienta los datos SIN importar la action en estático', () => {
        // Informe QA 5-dic: el calentado importa en estatico el fetcher minimo
        // (fetch GET a /api/search/popular), NO la server action pesada.
        assert.ok(trigger.includes('from "@/lib/search/popular-stocks-fetch"'), 'fetcher minimo estatico');
        assert.doesNotMatch(trigger, /from\s+['"][^'"]*finnhub\.actions['"]/, 'sin import de la action pesada (chunk eager limpio)');
        assert.ok(trigger.includes("import { warmPopularStocks } from \"@/lib/popular-stocks-loader\";"));
        assert.ok(trigger.includes('warmPopularStocks(fetchPopularStocks)'), 'el gatillo calienta via warmPopularStocks');
    });

    it('calienta con intención (pointerdown/focus) y al abrir', () => {
        assert.ok(/onPointerDown=\{preloadSearch\}/.test(trigger), 'intención ratón/táctil');
        assert.ok(/onFocus=\{preloadSearch\}/.test(trigger), 'intención teclado');
        assert.ok(/const preloadSearch = \(\) => \{[\s\S]*warmSearchData\(\);/.test(trigger), 'preloadSearch calienta datos además del chunk');
    });

    it('calienta en idle con fallback para Safari (sin requestIdleCallback)', () => {
        assert.ok(trigger.includes('requestIdleCallback(warmSearchData'), 'idle');
        assert.ok(trigger.includes('cancelIdleCallback'), 'limpieza del idle');
        assert.ok(trigger.includes('setTimeout(warmSearchData'), 'fallback setTimeout');
        assert.ok(trigger.includes('clearTimeout'), 'limpieza del fallback');
    });

    it('el idle tiene timeout acotado (8 s) y efecto sin dependencias (una vez por montaje)', () => {
        assert.ok(
            /requestIdleCallback\(warmSearchData, \{ timeout: 8000 \}\);\s*return \(\) => window\.cancelIdleCallback\(id\);\s*\}, \[\]\);/.test(trigger),
            'requestIdleCallback con timeout 8000 y deps []',
        );
    });

    it('abrir también calienta (openSearch pasa por preloadSearch, no solo por el chunk)', () => {
        assert.ok(/const openSearch = \(\) => \{\s*preloadSearch\(\);/.test(trigger), 'openSearch usa preloadSearch');
        assert.ok(/const preloadSearch = \(\) => \{\s*preloadDialog\(\);\s*warmSearchData\(\);/.test(trigger), 'preloadSearch = chunk + datos');
    });

    it('tras un fallo del calentado hay enfriamiento (no relanza la rafaga en cada intencion)', () => {
        assert.ok(loader.includes('WARM_FAILURE_COOLDOWN_MS'), 'constante de enfriamiento');
        assert.ok(loader.includes('lastWarmFailureAt = now();'), 'el fallo marca el instante');
        assert.ok(loader.includes('lastWarmFailureAt = 0;'), 'el reset de tests limpia el enfriamiento');
    });

    it('el fallo del calentado se traga en los dos niveles (import y fetch)', () => {
        assert.ok(/void loadPopularStocks\(fetcher\)\.catch\(\(\) => \{[\s\S]*\}\);/.test(loader), 'loader: fallo tragado, nunca cacheado');
        // El gatillo ya no importa nada dinamicamente: el fallo solo puede venir
        // del fetch, y lo traga el loader (nunca cacheado); al abrir se reintenta.
    });

    it('la paleta sigue cargando perezoso al abrir (dedup con el calentado)', () => {
        const dialog = source('components/SearchCommandDialog.tsx');
        assert.ok(dialog.includes('loadPopularStocks(fetchPopularStocks)'), 'la carga perezosa de apertura sigue intacta');
    });
});

/**
 * /alertas con muchas reglas: lista compacta y paginada, no una tarjeta de
 * ~448 px por regla (69 reglas = ~32.000 px). Estructura que no debe volver
 * atrás y objetivos táctiles de 44 px a 375 px.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const manager = readFileSync('components/alerts/AlertsManager.tsx', 'utf8');
const list = readFileSync('components/alerts/AlertsList.tsx', 'utf8');

test('el gestor no pinta todas las reglas con alerts.map: delega en la lista paginada', () => {
    assert.doesNotMatch(manager, /\balerts\.map\(/);
    assert.match(manager, /<AlertsList\b/);
    assert.match(manager, /channelsNotice=\{/, 'el aviso de canales se pasa una sola vez a la lista');
});

test('la lista empieza con 10 valores y permite ampliar el lote a 25 o 50', () => {
    assert.match(list, /import \{ Pagination \} from '@\/components\/ui\/pagination'/);
    assert.match(list, /paginateItems\(entries, page, pageSize\)/);
    assert.match(list, /useState<number>\(DEFAULT_PAGE_SIZE\)/);
    assert.match(list, /PAGE_SIZES = \[DEFAULT_PAGE_SIZE, 25, 50\]/);
    assert.match(readFileSync('lib/ux/pagination.ts', 'utf8'), /DEFAULT_PAGE_SIZE = 10/);
    assert.doesNotMatch(list, /IntersectionObserver|onScroll|infinite/i, 'sin scroll infinito');
});

test('objetivos táctiles de 44 px: fila de 72, chips, menú y botón ⋯', () => {
    const tokens = (re: RegExp) => (list.match(re) ?? []).length;
    assert.ok(tokens(/min-h-\[72px\]/g) >= 3, 'fila, grupo y botón ⋯ miden al menos 72 px');
    assert.match(list, /const CHIP =\s*'[^']*\bmin-h-11\b/);
    assert.match(list, /const item = '[^']*\bmin-h-11\b/);
    assert.match(list, /aria-haspopup="menu"[\s\S]{0,300}min-w-11/);
    assert.match(list, /className="min-h-11"/, 'buscador con 44 px sin tocar el Input compartido');
});

test('el menú ⋯ ofrece solo Editar, Silenciar/Reactivar y Eliminar', () => {
    // Solo los botones del menú: los querySelector('[role="menuitem"]') de la
    // navegación por teclado (#8247) no son opciones del menú.
    assert.equal((list.match(/^\s+role="menuitem"$/gm) ?? []).length, 4);
    assert.doesNotMatch(list, /onReview|reviewing/);
});

test('los títulos de reglas que no son de precio usan el nombre guardado', () => {
    assert.match(manager, /const ruleName = alert\.name\?\.trim\(\);\s*if \(ruleName\) return ruleName;/);
    assert.match(manager, /alert\.ruleType === 'thesis_invalidation'/);
    assert.match(manager, /const isPriceRule = alert\.ruleType !== 'thesis_invalidation'/);
});

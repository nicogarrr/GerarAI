import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Watchlist en móvil estrecho (<sm, 360-390 px), pasada móvil 20-dic-2026
// (Watchlist 4/10): la tarjeta apilaba las 10 métricas de la tabla y cada
// empresa ocupaba media pantalla. La tarjeta compacta se queda con lo
// esencial —empresa + estado de la tesis, precio/fecha y cambio en una
// fila, valor justo (o su motivo en llano) a ancho completo— y las
// métricas secundarias (1M, 1A, 52s, capitalización, PER, analistas,
// resultados) se ocultan solo bajo sm: vuelven desde sm y viven en la
// ficha a un toque. Escritorio (xl) y tablet (sm-xl) intactos: mismo DOM,
// sin duplicar filas ni controles nuevos en pantalla.

const src = readFileSync('app/(root)/watchlist/page.tsx', 'utf8');

const cellsByCol = new Map<string, string[]>();
for (const match of src.matchAll(/<TableCell[^>]*data-col="(\w+)"[^>]*className="([^"]*)"/g)) {
  const list = cellsByCol.get(match[1]) ?? [];
  list.push(match[2]);
  cellsByCol.set(match[1], list);
}

test('las métricas secundarias se ocultan solo bajo sm y vuelven en sm/xl', () => {
  for (const col of ['ret1m', 'ret1y', 'range52w', 'marketCap', 'pe', 'analyst', 'earnings']) {
    const classes = cellsByCol.get(col) ?? [];
    assert.ok(classes.length >= 1, `celda ${col} presente`);
    for (const cls of classes) {
      assert.match(cls, /(^|\s)hidden(\s|$)/, `${col} oculta en <sm: ${cls}`);
      assert.match(cls, /(^|\s)sm:block(\s|$)/, `${col} visible desde sm: ${cls}`);
      assert.match(cls, /xl:table-cell/, `${col} celda de tabla en xl: ${cls}`);
    }
  }
  // 1M/1A comparten plantilla (periodCell, data-col dinámico).
  assert.match(
    src,
    /className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-200 sm:block xl:table-cell xl:text-right"\s*\n\s*title=\{value === null/,
  );
});

test('precio, cambio y valor justo siguen visibles en móvil', () => {
  for (const col of ['price', 'change', 'fairValue']) {
    const classes = cellsByCol.get(col) ?? [];
    assert.ok(classes.length >= 1, `celda ${col} presente`);
    for (const cls of classes) {
      assert.doesNotMatch(cls, /(^|\s)hidden(\s|$)/, `${col} no se oculta: ${cls}`);
      assert.match(cls, /(^|\s)block(\s|$)/, `${col} bloque bajo xl: ${cls}`);
    }
  }
  // Precio | cambio en una fila y valor justo a ancho completo debajo,
  // sin tocar el orden DOM que usan sm-xl y la tabla xl.
  assert.match(cellsByCol.get('change')?.[0] ?? '', /max-sm:order-2/);
  for (const cls of cellsByCol.get('fairValue') ?? []) {
    assert.match(cls, /max-sm:order-3/);
    assert.match(cls, /max-sm:col-span-2/);
  }
});

test('el motivo del N/D esencial va en llano en móvil, sin toque extra', () => {
  // Definición + precio sin dato + valor justo sin dato.
  assert.equal(src.match(/emptyCellPlainOnMobile/g)?.length, 3);
  assert.match(src, /<span className="block font-sans text-sm font-normal leading-snug text-gray-400 sm:hidden">\{reason \?\? NA\}<\/span>/);
  assert.match(src, /emptyCellPlainOnMobile\(noQuoteReason\(stock\)\)/);
  assert.match(src, /emptyCellPlainOnMobile\(data\.unavailable/);
});

test('la cabecera móvil conserva tesis y esconde badges secundarios', () => {
  assert.equal(src.match(/<span className="hidden sm:contents">/g)?.length, 1);
  const thesis = src.indexOf('<TrackedAnalysisStatus');
  const badges = src.indexOf('<span className="hidden sm:contents">');
  assert.ok(thesis !== -1 && badges !== -1 && thesis < badges, 'estado de la tesis fuera del bloque oculto');
  // Detalle a un toque con affordance visible solo en móvil.
  assert.match(src, /href=\{`\/research\/\$\{stock\.symbol\}`\}/);
  assert.match(src, /<ChevronRight aria-hidden="true" className="size-5 shrink-0 text-gray-500 sm:hidden" \/>/);
});

test('el esqueleto de carga reserva solo la tarjeta compacta en móvil', () => {
  assert.match(src, /className=\{i < 3 \? `block min-w-0 max-xl:wrap-anywhere h-14 xl:table-cell/);
  assert.match(src, /'hidden min-w-0 max-xl:wrap-anywhere h-14 sm:block xl:table-cell'/);
});

test('sin scroll horizontal ni controles nuevos en pantalla', () => {
  assert.match(src, /<main id="content"[^>]*overflow-x-clip/);
  assert.match(src, /grid grid-cols-2 gap-x-3 gap-y-3/);
  // El selector de columnas existente no se duplica ni se añade otro.
  assert.equal(src.match(/<WatchlistColumnsPicker \/>/g)?.length, 1);
});

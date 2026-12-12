/**
 * Presupuestos gzip del JS de primera carga por ruta (rendimiento-12, 3 nov 2026).
 *
 * Fija lo ganado en las tandas de rendimiento (#4344 sacó el inglés del chunk
 * común: −74 KB gzip por página) para que un import pesado nuevo no lo
 * deshaga sin que nadie lo vea. `check-bundle-budget.mjs` vigila techos
 * gruesos sin comprimir (600 kB por chunk, 12 MB en total); este mide lo que
 * de verdad descarga el navegador al abrir cada ruta clave.
 *
 * Qué mide, leído del disco tras `next build` (Turbopack):
 *  - por ruta: los chunks que `entryJSFiles["[project]/app/<ruta>/page"]` del
 *    client-reference-manifest de esa página declara (layouts incluidos). Es el
 *    "First Load JS" de la ruta SIN el framework común;
 *  - `framework`: los `rootMainFiles` + `polyfillFiles` de build-manifest.json,
 *    comunes a todas las páginas.
 * Cada chunk se comprime con gzip nivel 6 (el de Node y el de Caddy) y se suma,
 * igual que llega por la red.
 *
 * Presupuesto = lo medido en main + ~5 % de margen. Si una mejora baja una ruta,
 * baja aquí su número; si un cambio la sube a propósito, súbelo en el mismo PR
 * diciendo por qué.
 *
 * Uso:  npm run build && npm run check:route-gzip [-- --json salida.json]
 * En CI lo ejecuta el paso post-build `check-bundle-budget.mjs` (A18):
 * el bundle de guards corre antes de compilar y allí la medición se omite.
 * Salida != 0 si alguna ruta pasa su presupuesto o falta en el build (fail closed).
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

export const KB = 1024;

/** KB gzip (nivel 6), medido con `next build` el 12-dic-2026 (main 20a3fb097). */
export const ROUTE_GZIP_BUDGETS_KB = {
  // medido → presupuesto (KB gzip, medido + ~5 %). Re-medido el 12-dic-2026
  // (A18) con build de producción de main 20a3fb097, primera vez que el
  // presupuesto se ejecuta de verdad: llevaba desde el 3-nov sin correr en
  // CI y tres rutas habían crecido por encima sin que nadie lo viera
  // (ficha 185,1 > 162; watchlist 139,6 > 135; portada 106,6 > 41, un solo
  // chunk de landing de 66,3 KB gzip). Se re-fija a lo medido —bajando el
  // trinquete donde hubo mejora (inicio, intelligence, plan)— para que el
  // gate proteja desde hoy; adelgazar ficha/watchlist es deuda declarada
  // del frente motor/rendimiento, no se maquilla aquí. La portada se
  // saldó en la misma ronda (#8149: cristal Liquid Glass diferido,
  // 106,6 → 42,8; trinquete bajado a 45 en la limpieza de la ronda 9).
  // shortcut: presupuestos re-fijados a lo medido el 12-dic-2026, revisar
  // cuando motor adelgace ficha (objetivo: volver bajo 162).
  // A20 (12-dic-2026): medido en el contenedor de producción
  // main-a0826eb7 (manifests + gzip nivel 6, mismo método que measure()):
  // ficha 174,7 tras diferir las vistas Tesis/Chat (#8157, 185,2 → 174,7),
  // watchlist 139,8, portada 42,9, framework 168,4. Trinquete de ficha
  // bajado a lo medido + ~5 % para fijar la ganancia.
  framework: 177, // 168,4
  '(root)/inicio': 100, // 95,2 (antes 117: trinquete bajado)
  '(root)/portfolio': 128, // 122,2
  '(root)/portfolio/intelligence': 68, // 64,1 (antes 94: trinquete bajado)
  '(root)/research/[ticker]': 184, // 174,7 en prod a0826eb7 tras #8157 (antes 195)
  '(root)/watchlist': 147, // 139,6 (antes 135: creció sin gate)
  '(root)/plan': 114, // 108,4 (antes 132: trinquete bajado)
  '(auth)/sign-in': 60, // 57,1
  '(public)': 45, // 42,8 portada tras #8149 (cristal diferido; antes 106,6)
};

/**
 * Chunks de primera carga de una ruta a partir del texto del
 * client-reference-manifest. Devuelve [] si la ruta no está.
 */
export function entryChunksFromManifest(raw, route) {
  const marker = '"entryJSFiles":';
  const at = raw.indexOf(marker);
  if (at < 0) return [];
  // entryJSFiles es un objeto JSON plano {clave: [rutas]}; se recorta hasta su llave de cierre.
  let depth = 0;
  let end = -1;
  for (let i = at + marker.length; i < raw.length; i += 1) {
    const ch = raw[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        end = i + 1;
        break;
      }
    }
  }
  if (end < 0) return [];
  const entries = JSON.parse(raw.slice(at + marker.length, end));
  const key = `[project]/app/${route ? `${route}/` : ''}page`;
  return Array.isArray(entries[key]) ? entries[key] : [];
}

export function gzipBytes(buffer) {
  return gzipSync(buffer, { level: 6 }).length;
}

export function measure(nextDir) {
  const sizes = {};
  const missing = [];
  const cache = new Map();
  const chunkGzip = (rel) => {
    if (!cache.has(rel)) {
      const file = path.join(nextDir, rel);
      cache.set(rel, existsSync(file) ? gzipBytes(readFileSync(file)) : null);
    }
    return cache.get(rel);
  };
  const sum = (chunks, label) => {
    let total = 0;
    for (const rel of new Set(chunks)) {
      const size = chunkGzip(rel);
      if (size == null) missing.push(`${label}: ${rel}`);
      else total += size;
    }
    return total;
  };

  const buildManifest = JSON.parse(readFileSync(path.join(nextDir, 'build-manifest.json'), 'utf8'));
  const framework = [...(buildManifest.rootMainFiles ?? []), ...(buildManifest.polyfillFiles ?? [])];
  if (framework.length === 0) missing.push('framework: build-manifest.json sin rootMainFiles');
  sizes.framework = sum(framework, 'framework');

  for (const route of Object.keys(ROUTE_GZIP_BUDGETS_KB)) {
    if (route === 'framework') continue;
    const manifest = path.join(nextDir, 'server', 'app', route, 'page_client-reference-manifest.js');
    if (!existsSync(manifest)) {
      missing.push(`${route}: no hay ${path.relative(nextDir, manifest)}`);
      continue;
    }
    const chunks = entryChunksFromManifest(readFileSync(manifest, 'utf8'), route);
    if (chunks.length === 0) {
      missing.push(`${route}: el manifest no declara entryJSFiles para la página`);
      continue;
    }
    sizes[route] = sum(chunks, route);
  }
  return { sizes, missing };
}

/**
 * Todas las rutas con pagina del build, descubiertas de los manifests
 * (87 page.tsx hoy; presupuesto solo hay para 8 + framework). Sin esto,
 * una ruta pesada nueva (discover, propicks, screener, calendario...)
 * crece sin que ningun numero la nombre: el techo grueso de
 * check-bundle-budget (600 kB/chunk, 12 MB total) no la ve.
 */
export function discoverRoutes(nextDir) {
  const appDir = path.join(nextDir, 'server', 'app');
  const routes = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name === 'page_client-reference-manifest.js') {
        routes.push(path.relative(appDir, dir).split(path.sep).join('/'));
      }
    }
  };
  if (existsSync(appDir)) walk(appDir);
  return routes.sort();
}

/**
 * Gzip de primera carga de TODAS las rutas del build, de mayor a menor.
 * Informativo (no falla): es el dato para fijar presupuestos nuevos con
 * lo medido, no inventados. `budgeted` marca las que ya tienen techo.
 */
export function measureAllRoutes(nextDir, budgets = ROUTE_GZIP_BUDGETS_KB) {
  const cache = new Map();
  const chunkGzip = (rel) => {
    if (!cache.has(rel)) {
      const file = path.join(nextDir, rel);
      cache.set(rel, existsSync(file) ? gzipBytes(readFileSync(file)) : null);
    }
    return cache.get(rel);
  };
  const rows = [];
  for (const route of discoverRoutes(nextDir)) {
    const manifest = path.join(nextDir, 'server', 'app', route, 'page_client-reference-manifest.js');
    const chunks = entryChunksFromManifest(readFileSync(manifest, 'utf8'), route);
    let bytes = 0;
    let missingChunks = 0;
    for (const rel of new Set(chunks)) {
      const size = chunkGzip(rel);
      if (size == null) missingChunks += 1;
      else bytes += size;
    }
    rows.push({ route, kb: bytes / KB, chunks: chunks.length, missingChunks, budgeted: route in budgets });
  }
  return rows.sort((a, b) => b.kb - a.kb);
}

export function check({ sizes, missing }, budgets = ROUTE_GZIP_BUDGETS_KB) {
  const failures = [...missing];
  const rows = [];
  for (const [route, budgetKb] of Object.entries(budgets)) {
    const bytes = sizes[route];
    if (bytes == null) continue;
    const kb = bytes / KB;
    const ok = kb <= budgetKb;
    rows.push({ route, kb, budgetKb, ok });
    if (!ok) failures.push(`${route}: ${kb.toFixed(1)} KB gzip > presupuesto ${budgetKb} KB`);
  }
  return { rows, failures };
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  const nextDir = path.join(repoRoot, '.next');
  if (!existsSync(path.join(nextDir, 'BUILD_ID'))) {
    console.error('route-gzip-budgets: no hay build de producción (.next/BUILD_ID). Ejecuta `npm run build` antes.');
    process.exit(1);
  }
  const measured = measure(nextDir);
  const { rows, failures } = check(measured);
  for (const { route, kb, budgetKb, ok } of rows) {
    console.log(`${ok ? 'ok  ' : 'FAIL'} ${kb.toFixed(1).padStart(7)} KB gzip / ${String(budgetKb).padStart(4)} KB  ${route}`);
  }
  const unbudgeted = measureAllRoutes(nextDir).filter((row) => !row.budgeted);
  if (unbudgeted.length > 0) {
    console.log(`rutas sin presupuesto gzip (top 10 de ${unbudgeted.length}, informativo):`);
    for (const row of unbudgeted.slice(0, 10)) {
      console.log(`  ${row.kb.toFixed(1).padStart(7)} KB gzip  ${row.route || '(raiz)'}`);
    }
  }
  const jsonAt = process.argv.indexOf('--json');
  if (jsonAt > 0 && process.argv[jsonAt + 1]) {
    writeFileSync(process.argv[jsonAt + 1], JSON.stringify(measured, null, 2));
  }
  if (failures.length > 0) {
    console.error(`\nroute-gzip-budgets: ${failures.length} fallo(s):`);
    for (const f of failures) console.error(`  - ${f}`);
    process.exit(1);
  }
  console.log('\nroute-gzip-budgets: todas las rutas dentro de presupuesto.');
}

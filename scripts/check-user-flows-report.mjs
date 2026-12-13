import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

// Playwright puede terminar con código 0 aunque todos los casos sean skip.
// Exigir resultados ejecutados, no solo el resumen o los títulos del listado.
export function checkUserFlows(report) {
  if (report.errors?.length !== 0) throw new Error('Errores globales de Playwright o informe inválido');
  // Playwright omite el prefijo @ de las etiquetas en su JSON.
  const required = new Set(['watchlist-es-desktop', 'watchlist-es-mobile', 'watchlist-en-desktop', 'watchlist-en-mobile']);
  let passed = 0;
  function visit(suite) {
    for (const spec of suite.specs ?? []) {
      for (const test of spec.tests) {
        if (test.status !== 'expected' || test.expectedStatus !== 'passed' || test.results.at(-1)?.status !== 'passed') {
          throw new Error(`Flujo no superado limpiamente: ${spec.title} (${test.status})`);
        }
        passed++;
        for (const tag of spec.tags) required.delete(tag);
      }
    }
    for (const child of suite.suites ?? []) visit(child);
  }
  visit(report);
  const stats = report.stats;
  if (!passed || stats?.expected !== passed || stats.skipped !== 0 || stats.unexpected !== 0 || stats.flaky !== 0) {
    throw new Error('Informe de flujos vacío, incompleto o con casos omitidos, fallidos o inestables');
  }
  if (required.size) throw new Error(`Faltan flujos: ${[...required].join(', ')}`);
  return passed;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const count = checkUserFlows(JSON.parse(readFileSync(process.argv[2], 'utf8')));
  console.log(`Flujos: ${count} superados sin omisiones; seguimiento ES/EN en escritorio y móvil.`);
}

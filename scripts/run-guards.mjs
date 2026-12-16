/**
 * Runner del bundle de guards.
 *
 * Descubre `scripts/*.test.{ts,mjs}` por glob y los ejecuta todos en una sola
 * invocacion de `node --test`. El bundle se define por convencion de nombre,
 * no por una lista manual en package.json: asi un guard nuevo se ejecuta sin
 * que nadie se acuerde de cablearlo (5 guards existian, pasaban y no
 * corrian nunca en ningun sitio).
 *
 * Contrato:
 *  - descubrimiento por `node:fs` + `path` (nunca separadores hardcodeados),
 *    para que funcione igual en Windows (dev) y Linux (CI);
 *  - `cwd` = raiz del repo, porque los guards leen el codigo con rutas
 *    relativas al repo (`readFileSync('components/...')`);
 *  - salida heredada de `node:test` sin filtrar;
 *  - exit code propagado tal cual: un guard rojo hunde el script.
 *  - preflight de entorno (fail-closed): una parte del bundle es dinamica
 *    —importa typescript/react/better-auth/eslint/lucide-react, transpila y
 *    renderiza componentes, o lanza git/python3/bash—. Sin `npm ci` o sin
 *    esas herramientas, decenas de guards mueren al cargar con
 *    ERR_MODULE_NOT_FOUND / ENOENT y el parte parece «51 fallos de
 *    producto» cuando es un solo problema de entorno. El preflight lo
 *    dice una vez, con el arreglo, y no ejecuta nada a medias. Lo mismo
 *    con el compacto inglés desactualizado: si un cambio de claves es/en
 *    no regenera en.compact.json, cada guard que importa
 *    lib/i18n/messages muere al cargar («Invalid compact English
 *    dictionary», 80 ficheros el 2026-12-16 tras #9978) y el parte
 *    parece un derrumbe del producto cuando es un solo generado viejo.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { compactEnglishError } from './i18n-compact-en.mjs';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SCRIPTS_DIR = path.join(REPO_ROOT, 'scripts');

/** Herramientas externas que algun guard lanza de verdad (spawnSync). */
export const GUARD_TOOLS = ['git', 'python3', 'bash'];

/**
 * Problemas de entorno que harian fallar guards dinamicos sin que el
 * producto este mal. Funcion pura sobre sondas inyectadas para poder
 * probarla sin tocar el entorno real (scripts/run-guards-preflight.test.mjs).
 *
 * @param {{nodeVersion: string, declaredDeps: string[],
 *          depInstalled: (name: string) => boolean,
 *          toolAvailable: (name: string) => boolean,
 *          compactError?: string | null}} probes
 * @returns {string[]} mensajes accionables; vacio = entorno listo.
 */
export function preflightProblems({ nodeVersion, declaredDeps, depInstalled, toolAvailable, compactError }) {
  const problems = [];
  const major = Number.parseInt(String(nodeVersion).replace(/^v/, ''), 10);
  if (!Number.isFinite(major) || major < 22) {
    problems.push(
      `node ${nodeVersion} es demasiado viejo: el bundle usa --experimental-strip-types y mock.module (Node >= 22, como CI).`,
    );
  }
  const missingDeps = declaredDeps.filter((name) => !depInstalled(name));
  if (missingDeps.length > 0) {
    problems.push(
      `faltan ${missingDeps.length} dependencia(s) en node_modules (${missingDeps.slice(0, 8).join(', ')}${missingDeps.length > 8 ? ', …' : ''}): ejecuta \`npm ci\` antes de test:guards. Sin eso, los guards que importan typescript/react/better-auth/eslint mueren al cargar y cuentan como fallos de producto.`,
    );
  }
  for (const tool of GUARD_TOOLS) {
    if (!toolAvailable(tool)) {
      problems.push(
        `falta \`${tool}\` en el PATH: hay guards que lo lanzan (git: repo-hygiene/pre-push/vercel-ignore; python3: investor-ficha/yahoo-chart; bash: lhci/pre-push/npm-audit). Instálalo o el bundle no puede correr entero.`,
      );
    }
  }
  if (compactError) {
    problems.push(
      `${compactError} Sin regenerar, cada guard dinámico que importa lib/i18n/messages muere al cargar con «Invalid compact English dictionary» y el parte parece decenas de fallos de producto.`,
    );
  }
  return problems;
}

function runPreflight() {
  let declaredDeps = [];
  try {
    const pkg = JSON.parse(readFileSync(path.join(REPO_ROOT, 'package.json'), 'utf8'));
    declaredDeps = [...Object.keys(pkg.dependencies ?? {}), ...Object.keys(pkg.devDependencies ?? {})];
  } catch (error) {
    console.error(`run-guards: no se pudo leer package.json: ${error.message}`);
    process.exit(1);
  }
  // El compacto se comprueba con la misma función que check:i18n (bytes
  // exactos contra es/en de hoy); si ni siquiera se puede generar (clave
  // en desconocida, hoja inválida), eso también es un solo problema
  // accionable, no 80 crashes de importación.
  let compactError = null;
  try {
    compactError = compactEnglishError(path.join(REPO_ROOT, 'lib', 'i18n', 'messages'));
  } catch (error) {
    compactError = `i18n: no se pudo generar el compacto inglés (${error.message}); corrige lib/i18n/messages/{es,en} y regenera con \`node scripts/i18n-compact-en.mjs\` (nunca a mano).`;
  }
  const problems = preflightProblems({
    nodeVersion: process.version,
    declaredDeps,
    depInstalled: (name) => existsSync(path.join(REPO_ROOT, 'node_modules', name, 'package.json')),
    toolAvailable: (tool) => spawnSync(tool, ['--version'], { stdio: 'ignore' }).status === 0,
    compactError,
  });
  if (problems.length > 0) {
    console.error('run-guards: entorno incompleto, no se ejecuta el bundle a medias:');
    for (const problem of problems) console.error(`  - ${problem}`);
    process.exit(1);
  }
}

function main() {
  runPreflight();

  let entries = [];
  try {
    entries = readdirSync(SCRIPTS_DIR, { withFileTypes: true });
  } catch (error) {
    console.error(`run-guards: no se pudo leer ${SCRIPTS_DIR}: ${error.message}`);
    process.exit(1);
  }

  const guards = entries
    .filter((entry) => entry.isFile() && /\.test\.(ts|mjs)$/.test(entry.name))
    .map((entry) => entry.name)
    .sort();

  if (guards.length === 0) {
    // Fallo cerrado: un bundle vacio por un glob roto pasaria en verde y no
    // comprobaria nada. Un guard que no corre es un guard que no existe.
    console.error('run-guards: no se encontro ningun scripts/*.test.{ts,mjs} (bundle vacio).');
    process.exit(1);
  }

  const files = guards.map((name) => path.posix.join('scripts', name));

  console.log(`run-guards: ${files.length} guard(s) descubiertos en scripts/*.test.{ts,mjs}`);

  // `--coverage`: además mide qué líneas de lib/, components/ y middleware.ts
  // ejecutan los guards (cobertura nativa de node:test) y la deja en LCOV para
  // scripts/frontend-coverage-summary.mjs. Sin el flag, el runner es el de
  // siempre. Ver docs/FRONTEND_TESTS.md.
  const withCoverage = process.argv.includes('--coverage');
  const coverageArgs = withCoverage
    ? [
        '--experimental-test-coverage',
        '--test-coverage-include=lib/**',
        '--test-coverage-include=components/**',
        '--test-coverage-include=middleware.ts',
        '--test-reporter=spec',
        '--test-reporter-destination=stdout',
        '--test-reporter=lcov',
        `--test-reporter-destination=${path.posix.join('coverage', 'frontend', 'guards.lcov')}`,
      ]
    : [];
  if (withCoverage) mkdirSync(path.join(REPO_ROOT, 'coverage', 'frontend'), { recursive: true });

  const result = spawnSync(process.execPath, ['--experimental-strip-types', '--experimental-test-module-mocks', ...coverageArgs, '--test', ...files], {
    cwd: REPO_ROOT,
    stdio: 'inherit',
  });

  if (result.error) {
    console.error(`run-guards: no se pudo lanzar node --test: ${result.error.message}`);
    process.exit(1);
  }

  if (result.signal) {
    console.error(`run-guards: node --test terminado por la senal ${result.signal}.`);
    process.exit(1);
  }

  process.exitCode = result.status === null ? 1 : result.status;
}

// Solo corre como script; importarlo (su guard) no lanza el bundle.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}

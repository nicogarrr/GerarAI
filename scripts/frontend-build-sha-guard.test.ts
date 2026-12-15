import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

// El front incrusta NEXT_PUBLIC_BUILD_SHA en compilación (next.config.ts, desde
// VERCEL_GIT_COMMIT_SHA o APP_BUILD_SHA). Sin ARG en el Dockerfile y sin build
// arg en el compose, el build sale "unknown" y el backend no puede descartar
// ChunkLoadError de builds viejos (fail-open). Este guard lo impide.
const dockerfile = readFileSync('Dockerfile', 'utf8');
const compose = readFileSync('docker-compose.frontend.yml', 'utf8');
const nextConfig = readFileSync('next.config.ts', 'utf8');

test('next.config.ts lee APP_BUILD_SHA para el build del front', () => {
  assert.match(nextConfig, /APP_BUILD_SHA/);
});

const oracleSha = '1122334455667788990011223344556677889900';
const vercelSha = '9988776655443322110099887766554433221100';

function bakedBuildSha(vercel: string | undefined, oracle: string | undefined): string {
  const env = { ...process.env };
  delete env.VERCEL_GIT_COMMIT_SHA;
  delete env.APP_BUILD_SHA;
  if (vercel !== undefined) env.VERCEL_GIT_COMMIT_SHA = vercel;
  if (oracle !== undefined) env.APP_BUILD_SHA = oracle;
  const config = spawnSync(process.execPath, ['--input-type=module', '-e',
    "import config from './next.config.ts'; process.stdout.write(config.env.NEXT_PUBLIC_BUILD_SHA);"],
    { env, encoding: 'utf8' });
  assert.equal(config.status, 0, config.stderr);
  return config.stdout;
}

test('el SHA válido de Vercel conserva prioridad sobre el de Oracle', () => {
  assert.equal(bakedBuildSha(vercelSha, oracleSha), vercelSha);
});

test('un SHA de Vercel vacío o inválido no oculta el SHA válido de Oracle', () => {
  for (const invalid of ['', ' ', 'not-a-commit', `${vercelSha}0`]) {
    assert.equal(bakedBuildSha(invalid, oracleSha), oracleSha, JSON.stringify(invalid));
  }
});

test('sin un SHA válido de 40 caracteres, no se publica un build inventado', () => {
  assert.equal(bakedBuildSha(undefined, undefined), '');
  assert.equal(bakedBuildSha(undefined, `${oracleSha}0`), '');
  assert.equal(bakedBuildSha('bad', '11223344'), '');
});

test('el Dockerfile declara ARG APP_BUILD_SHA y lo exporta antes de npm run build', () => {
  const arg = dockerfile.indexOf('ARG APP_BUILD_SHA');
  const env = dockerfile.indexOf('ENV APP_BUILD_SHA=$APP_BUILD_SHA');
  const build = dockerfile.indexOf('RUN npm run build');
  assert.ok(arg >= 0, 'falta ARG APP_BUILD_SHA');
  assert.ok(env > arg, 'falta ENV APP_BUILD_SHA después del ARG');
  assert.ok(build > env, 'ARG/ENV deben ir antes de npm run build');
});

test('el stage runner repite APP_BUILD_SHA en runtime y el builder da heap al typecheck', () => {
  const runner = dockerfile.indexOf('FROM base AS runner');
  assert.ok(runner >= 0, 'falta el stage runner');
  const runnerArg = dockerfile.indexOf('ARG APP_BUILD_SHA', runner);
  const runnerEnv = dockerfile.indexOf('ENV APP_BUILD_SHA=$APP_BUILD_SHA', runner);
  assert.ok(runnerArg > runner, 'falta ARG APP_BUILD_SHA en el runner (env runtime)');
  assert.ok(runnerEnv > runnerArg, 'falta ENV APP_BUILD_SHA en el runner');
  // Sin heap extra, la fase TypeScript de next build muere por OOM (A14) y
  // el pipeline vuelve al workaround ignoreBuildErrors=true.
  const heap = dockerfile.indexOf('ENV NODE_OPTIONS=--max-old-space-size=4096');
  const build = dockerfile.indexOf('RUN npm run build');
  assert.ok(heap >= 0 && heap < build, 'falta NODE_OPTIONS con heap antes de npm run build');
});

test('docker-compose.frontend.yml pasa APP_BUILD_SHA como build arg sin hacerlo obligatorio', () => {
  assert.match(compose, /^\s+APP_BUILD_SHA: \$\{APP_BUILD_SHA:-\}\s*$/m);
  assert.doesNotMatch(compose, /APP_BUILD_SHA:\?/);
});

// Doble build en pantalla (pie/forgot/Ajustes con SHAs distintos,
// 2026-12-14): la versión visible tiene UNA fuente (lib/config/brand) y
// UN componente que la pinta (AppVersion). Si difieren en pantalla son
// dos contenedores sirviendo a la vez, y se detecta desde fuera con la
// cabecera x-gerarai-build del middleware o el build de /api/health.
test('pie público y Ajustes pintan la versión con el mismo componente', () => {
  const publicLayout = readFileSync('app/(public)/layout.tsx', 'utf8');
  const settings = readFileSync('app/(root)/settings/page.tsx', 'utf8');
  for (const [name, source] of [['pie público', publicLayout], ['Ajustes', settings]]) {
    assert.match(source, /<AppVersion \/>/, `${name} debe usar <AppVersion />`);
    assert.doesNotMatch(source, /APP_BUILD_SHA_SHORT|APP_VERSION/, `${name} no debe leer la versión por su cuenta`);
  }
});

test('el middleware estampa x-gerarai-build y /api/health expone el build', () => {
  const middleware = readFileSync('middleware.ts', 'utf8');
  assert.match(middleware, /x-gerarai-build/);
  assert.match(middleware, /APP_BUILD_SHA_SHORT/);
  const health = readFileSync('app/api/health/route.ts', 'utf8');
  assert.match(health, /build: APP_BUILD_SHA_SHORT/);
});

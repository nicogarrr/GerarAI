import assert from 'node:assert/strict';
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

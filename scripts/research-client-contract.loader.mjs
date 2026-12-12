/**
 * Loader mínimo para el contrato de research client.
 *
 * Node no resuelve el alias @/ ni debe arrancar next/cache. El loader mantiene
 * el código de producción bajo prueba y sustituye sólo dependencias de runtime
 * externas por stubs deterministas.
 */
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export async function resolve(specifier, context, nextResolve) {
  const map = new Map([
    ['@/lib/auth/require-user', 'guard-stub:require-user'],
    ['@/lib/auth/research-identity', 'guard-stub:research-identity'],
    ['@/lib/types/errors', new URL('../lib/types/errors.ts', import.meta.url).href],
    ['@/lib/research/error-detail', new URL('../lib/research/error-detail.ts', import.meta.url).href],
    ['@/lib/research/rate-limit', new URL('../lib/research/rate-limit.ts', import.meta.url).href],
    ['@/lib/research/client', new URL('../lib/research/client.ts', import.meta.url).href],
    ['@/lib/brain/history', new URL('../lib/brain/history.ts', import.meta.url).href],
    ['@/lib/chat/expert-team', new URL('../lib/chat/expert-team.ts', import.meta.url).href],
    ['@/lib/chat/citations', new URL('../lib/chat/citations.ts', import.meta.url).href],
    ['@/lib/paginate-all', new URL('../lib/paginate-all.ts', import.meta.url).href],
    ['@/lib/paginated-backend', new URL('../lib/paginated-backend.ts', import.meta.url).href],
    ['@/lib/research/sources-inventory', new URL('../lib/research/sources-inventory.ts', import.meta.url).href],
    ['@/lib/news-landing', new URL('../lib/news-landing.ts', import.meta.url).href],
    ['@/lib/research/backend-error-locale', 'guard-stub:request-locale'],
    ['next/cache', 'guard-stub:next-cache'],
    ['@/lib/actions/ai-availability.actions', 'guard-stub:ai-availability'],
  ]);
  const mapped = map.get(specifier);
  if (mapped) return { url: mapped, shortCircuit: true };
  // Alias @/ generico: el mapa explicito de arriba manda (stubs); cualquier
  // otro @/ nuevo en el codigo bajo prueba resuelve al fichero real .ts/.tsx
  // en vez de tumbar el guard con ERR_MODULE_NOT_FOUND (paso con
  // ai-availability.actions al entrar en brain.actions).
  if (specifier.startsWith('@/')) {
    for (const ext of ['.ts', '.tsx', '/index.ts', '/index.tsx']) {
      const url = new URL(`../${specifier.slice(2)}${ext}`, import.meta.url);
      if (existsSync(fileURLToPath(url))) return { url: url.href, shortCircuit: true };
    }
  }
  // Relativos sin extension dentro del codigo bajo prueba (p. ej.
  // lib/market/search-results -> ../search-query): node exige extension.
  if ((specifier.startsWith('./') || specifier.startsWith('../')) && context.parentURL && !/\.[a-z]+$/.test(specifier)) {
    for (const ext of ['.ts', '.tsx', '/index.ts', '/index.tsx']) {
      const url = new URL(`${specifier}${ext}`, context.parentURL);
      if (existsSync(fileURLToPath(url))) return { url: url.href, shortCircuit: true };
    }
  }
  return nextResolve(specifier, context);
}

export async function load(url, context, nextLoad) {
  if (url === 'guard-stub:require-user') {
    return {
      format: 'module',
      source: [
        'export async function requireAuthenticatedUser() {',
        "  return { id: 'contract-test-user', email: 'contract@test', name: 'Contract' };",
        '}',
      ].join('\n'),
      shortCircuit: true,
    };
  }
  if (url === 'guard-stub:research-identity') {
    return {
      format: 'module',
      source: [
        'export async function normalizeResearchBody(body) {',
        "  return typeof body === 'string' ? { body } : {};",
        '}',
        'export async function researchIdentityHeaders() {',
        "  return { 'X-CavaAI-User': 'contract-test-user' };",
        '}',
      ].join('\n'),
      shortCircuit: true,
    };
  }
  if (url === 'guard-stub:request-locale') {
    return {
      format: 'module',
      source: "export async function requestLocale() { return 'es'; }",
      shortCircuit: true,
    };
  }
  if (url === 'guard-stub:ai-availability') {
    return {
      format: 'module',
      source: "export async function getAiAvailability(feature) { return { feature, state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null }; }",
      shortCircuit: true,
    };
  }
  if (url === 'guard-stub:next-cache') {
    return {
      format: 'module',
      source: ['export function revalidatePath() {}'].join('\n'),
      shortCircuit: true,
    };
  }
  return nextLoad(url, context);
}

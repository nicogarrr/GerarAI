/**
 * Informa a /api/client-errors (PR 2 del autoarreglo) de un error del navegador.
 *
 * Reglas: nunca lanza ni bloquea la UI; solo envía lo que el backend acepta
 * (mensaje, stack, pathname sin query ni hash, tipo, digest, build, clase de
 * dispositivo); sin cookies, usuario ni IP; como mucho MAX_REPORTS por carga
 * de página y una vez por firma, para que un bucle de errores no inunde.
 */

export type ClientErrorKind = 'boundary' | 'global' | 'onerror' | 'unhandledrejection';
export type UaClass = 'mobile' | 'desktop' | 'bot';

export const CLIENT_ERRORS_ENDPOINT = '/api/client-errors';
export const MAX_MESSAGE = 500;
export const MAX_STACK = 4000;
export const MAX_ROUTE = 200;
export const MAX_DIGEST = 64;
export const MAX_BUILD = 40;
export const MAX_REPORTS = 5;

export interface ClientErrorPayload {
  message: string;
  stack?: string;
  route: string;
  kind: ClientErrorKind;
  digest?: string;
  build: string;
  ua_class: UaClass;
}

export function uaClassOf(userAgent: string | undefined | null): UaClass {
  const ua = userAgent ?? '';
  if (/bot|crawler|spider|headless|lighthouse/i.test(ua)) return 'bot';
  if (/mobi|android|iphone|ipad|ipod/i.test(ua)) return 'mobile';
  return 'desktop';
}

/** Solo el pathname: sin esquema, host, query ni hash. */
export function pathnameOf(href: string | undefined | null): string {
  const raw = href ?? '';
  const noHash = raw.split('#')[0] ?? '';
  const noQuery = noHash.split('?')[0] ?? '';
  const withoutOrigin = noQuery.replace(/^[a-z][a-z0-9+.-]*:\/\/[^/]*/i, '');
  const path = withoutOrigin.startsWith('/') ? withoutOrigin : `/${withoutOrigin}`;
  return path.slice(0, MAX_ROUTE);
}

function textOf(value: unknown): string {
  if (value instanceof Error) return value.message || value.name || 'Error';
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return String(value);
  }
}

export function buildClientErrorPayload(
  error: unknown,
  kind: ClientErrorKind,
  env: { href?: string | null; userAgent?: string | null; build?: string | null } = {},
): ClientErrorPayload {
  const message = textOf(error).trim().slice(0, MAX_MESSAGE) || 'Error desconocido';
  const stack = error instanceof Error && typeof error.stack === 'string' ? error.stack.slice(0, MAX_STACK) : undefined;
  const rawDigest = (error as { digest?: unknown } | null)?.digest;
  const digest = typeof rawDigest === 'string' && rawDigest ? rawDigest.slice(0, MAX_DIGEST) : undefined;
  return {
    message,
    ...(stack ? { stack } : {}),
    route: pathnameOf(env.href),
    kind,
    ...(digest ? { digest } : {}),
    build: (env.build ?? '').slice(0, MAX_BUILD) || 'unknown',
    ua_class: uaClassOf(env.userAgent),
  };
}

const sent = new Set<string>();

/** Solo para tests: vacía el contador y las firmas ya enviadas. */
export function resetClientErrorReports(): void {
  sent.clear();
}

function signatureOf(p: ClientErrorPayload): string {
  return [p.kind, p.message, (p.stack ?? '').split('\n').slice(0, 3).join('|')].join('::');
}

/** Devuelve true si se intentó el envío; false si se descartó (duplicado, tope, sin navegador). */
export function reportClientError(error: unknown, kind: ClientErrorKind): boolean {
  try {
    if (typeof window === 'undefined') return false;
    if (sent.size >= MAX_REPORTS) return false;
    const payload = buildClientErrorPayload(error, kind, {
      href: window.location?.pathname,
      userAgent: window.navigator?.userAgent,
      build: process.env.NEXT_PUBLIC_BUILD_SHA,
    });
    const signature = signatureOf(payload);
    if (sent.has(signature)) return false;
    sent.add(signature);
    const body = JSON.stringify(payload);
    if (typeof navigator.sendBeacon === 'function') {
      const queued = navigator.sendBeacon(CLIENT_ERRORS_ENDPOINT, new Blob([body], { type: 'application/json' }));
      if (queued) return true;
    }
    void fetch(CLIENT_ERRORS_ENDPOINT, {
      method: 'POST',
      body,
      headers: { 'Content-Type': 'application/json' },
      keepalive: true,
      credentials: 'omit',
    }).catch(() => undefined);
    return true;
  } catch {
    return false;
  }
}

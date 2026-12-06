// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  buildClientErrorPayload,
  CLIENT_ERRORS_ENDPOINT,
  MAX_BUILD,
  MAX_DIGEST,
  MAX_MESSAGE,
  MAX_REPORTS,
  MAX_ROUTE,
  MAX_STACK,
  pathnameOf,
  reportClientError,
  resetClientErrorReports,
  uaClassOf,
} from '@/lib/report-client-error';

describe('uaClassOf / pathnameOf', () => {
  it('clasifica bot, móvil y escritorio', () => {
    expect(uaClassOf('Googlebot/2.1')).toBe('bot');
    expect(uaClassOf('HeadlessChrome/120')).toBe('bot');
    expect(uaClassOf('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Mobile')).toBe('mobile');
    expect(uaClassOf('Mozilla/5.0 (Linux; Android 14)')).toBe('mobile');
    expect(uaClassOf('Mozilla/5.0 (Windows NT 10.0) Chrome/120')).toBe('desktop');
    expect(uaClassOf(undefined)).toBe('desktop');
  });
  it('deja solo el pathname: sin esquema, host, query ni hash', () => {
    expect(pathnameOf('https://gerarai.duckdns.org/research/AAPL?token=abc#x')).toBe('/research/AAPL');
    expect(pathnameOf('/watchlist?anadir=1')).toBe('/watchlist');
    expect(pathnameOf('research/x')).toBe('/research/x');
    expect(pathnameOf(undefined)).toBe('/');
    expect(pathnameOf(`/${'a'.repeat(500)}`)).toHaveLength(MAX_ROUTE);
  });
});

describe('buildClientErrorPayload', () => {
  it('Error con digest: mensaje, stack, digest, ruta, build y clase', () => {
    const error = Object.assign(new Error('boom'), { digest: 'abc123' });
    const p = buildClientErrorPayload(error, 'boundary', { href: '/portfolio?x=1', userAgent: 'iPhone Mobile', build: 'sha1' });
    expect(p).toMatchObject({ message: 'boom', digest: 'abc123', route: '/portfolio', kind: 'boundary', build: 'sha1', ua_class: 'mobile' });
    expect(typeof p.stack).toBe('string');
  });
  it('recorta a los topes del backend', () => {
    const error = new Error('m'.repeat(900));
    error.stack = 's'.repeat(9000);
    const p = buildClientErrorPayload(Object.assign(error, { digest: 'd'.repeat(200) }), 'global', { build: 'b'.repeat(90) });
    expect(p.message).toHaveLength(MAX_MESSAGE);
    expect(p.stack).toHaveLength(MAX_STACK);
    expect(p.digest).toHaveLength(MAX_DIGEST);
    expect(p.build).toHaveLength(MAX_BUILD);
  });
  it('rechazos que no son Error: texto, objeto y sin mensaje; sin build es "unknown"', () => {
    expect(buildClientErrorPayload('fallo', 'unhandledrejection').message).toBe('fallo');
    expect(buildClientErrorPayload({ a: 1 }, 'onerror').message).toBe('{"a":1}');
    expect(buildClientErrorPayload(new Error(''), 'onerror').message).toBe('Error');
    expect(buildClientErrorPayload(undefined, 'onerror').message).toBe('Error desconocido');
    const p = buildClientErrorPayload('x', 'onerror');
    expect(p.build).toBe('unknown');
    expect(p.stack).toBeUndefined();
    expect(p.digest).toBeUndefined();
  });
  it('un objeto circular no rompe', () => {
    const o: Record<string, unknown> = {};
    o.self = o;
    expect(buildClientErrorPayload(o, 'onerror').message).toBe('[object Object]');
  });
});

describe('reportClientError', () => {
  const beacon = vi.fn();
  beforeEach(() => {
    resetClientErrorReports();
    beacon.mockReset().mockReturnValue(true);
    Object.defineProperty(navigator, 'sendBeacon', { value: beacon, configurable: true });
  });
  afterEach(() => vi.unstubAllGlobals());

  it('envía con sendBeacon al relé del mismo origen, sin cookies ni datos extra', async () => {
    expect(reportClientError(new Error('uno'), 'onerror')).toBe(true);
    expect(beacon).toHaveBeenCalledTimes(1);
    const [url, blob] = beacon.mock.calls[0] as [string, Blob];
    expect(url).toBe(CLIENT_ERRORS_ENDPOINT);
    const body = JSON.parse(await blob.text());
    expect(Object.keys(body).sort()).toEqual(['build', 'kind', 'message', 'route', 'stack', 'ua_class']);
    expect(body.kind).toBe('onerror');
  });
  it('misma firma dos veces: solo se envía la primera', () => {
    const error = new Error('igual');
    expect(reportClientError(error, 'boundary')).toBe(true);
    expect(reportClientError(error, 'boundary')).toBe(false);
    expect(reportClientError('texto', 'boundary')).toBe(true);
    expect(reportClientError('texto', 'global')).toBe(true);
    expect(beacon).toHaveBeenCalledTimes(3);
  });
  it('tope por carga de página', () => {
    for (let i = 0; i < MAX_REPORTS; i += 1) expect(reportClientError(`e${i}`, 'onerror')).toBe(true);
    expect(reportClientError('uno más', 'onerror')).toBe(false);
    expect(beacon).toHaveBeenCalledTimes(MAX_REPORTS);
  });
  it('sin sendBeacon (o si lo rechaza) cae a fetch keepalive sin credenciales', () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);
    beacon.mockReturnValue(false);
    expect(reportClientError('rechazado', 'global')).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(CLIENT_ERRORS_ENDPOINT);
    expect(init).toMatchObject({ method: 'POST', keepalive: true, credentials: 'omit' });
  });
  it('nunca lanza: fetch que falla o beacon que revienta', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('red')));
    beacon.mockReturnValue(false);
    expect(reportClientError('a', 'onerror')).toBe(true);
    beacon.mockImplementation(() => {
      throw new Error('beacon roto');
    });
    expect(reportClientError('b', 'onerror')).toBe(false);
  });
});

describe('cableado', () => {
  it('el layout raíz monta los listeners y next.config inyecta el SHA del build', async () => {
    const { readFileSync } = await import('node:fs');
    expect(readFileSync('app/layout.tsx', 'utf8')).toMatch(/<ClientErrorListeners \/>/);
    expect(readFileSync('next.config.ts', 'utf8')).toMatch(/NEXT_PUBLIC_BUILD_SHA:[^\n]*VERCEL_GIT_COMMIT_SHA[^\n]*slice\(0, 40\)/);
  });
});

// @vitest-environment node
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * Proxy same-origin del ranking de fosos: el enlace CSV de la página apunta a
 * /api/moat/ranking?format=csv y esta route ES quien firma y retransmite al
 * data-engine (antes el enlace caía en el catch-all y devolvía 404 JSON).
 */

vi.hoisted(() => {
  process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

vi.mock('@/lib/auth/require-user', () => ({
  requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
}));
vi.mock('@/lib/auth/research-identity', () => ({
  researchIdentityHeaders: vi.fn(async () => ({ 'x-research-identity': 'signed' })),
}));
vi.mock('@/lib/auth/route-auth', () => ({
  withAuthErrors: (handler: never) => handler,
}));

import { GET } from '@/app/api/moat/ranking/route';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
  fetchMock.mockReset();
});

describe('proxy /api/moat/ranking', () => {
  it('format=csv retransmite el CSV del backend con su content-type y filename', async () => {
    fetchMock.mockResolvedValue(
      new Response('section,ticker\nevaluated,ACME\n', {
        status: 200,
        headers: { 'Content-Type': 'text/csv' },
      }),
    );
    const res = await GET(new Request('http://localhost/api/moat/ranking?format=csv') as never);
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toBe('text/csv');
    expect(res.headers.get('content-disposition')).toContain('moat-ranking.csv');
    const url = fetchMock.mock.calls[0][0] as string;
    expect(url).toContain('http://backend:8000/api/moat/ranking');
    expect(url).toContain('format=csv');
  });

  it('el fetch al backend recibe las cabeceras firmadas de identidad Research OS', async () => {
    fetchMock.mockResolvedValue(
      new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    await GET(new Request('http://localhost/api/moat/ranking') as never);
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.headers).toEqual({ 'x-research-identity': 'signed' });
    // A16 rendimiento: el proxy lleva plazo, no espera sin limite.
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it('plazo vencido a mitad del cuerpo: 502 honesto, no 500 sin tratar', async () => {
    const cortada = new Response('{}', { status: 200 });
    vi.spyOn(cortada, 'arrayBuffer').mockRejectedValueOnce(new DOMException('timed out', 'TimeoutError'));
    fetchMock.mockResolvedValueOnce(cortada);
    const res = await GET(new Request('http://localhost/api/moat/ranking') as never);
    expect(res.status).toBe(502);
  });

  it.each([500, 401])('upstream %i se propaga como error, nunca pasa con cuerpo', async (status) => {
    fetchMock.mockResolvedValue(
      new Response('{"detail":"boom"}', { status, headers: { 'Content-Type': 'application/json' } }),
    );
    const res = await GET(new Request('http://localhost/api/moat/ranking') as never);
    expect(res.status).toBe(status);
    const body = (await res.json()) as { detail: string };
    expect(body.detail).toContain(`Motor de research no disponible (${status})`);
  });

  it('sin format: pide JSON y propaga filtros sector y min_confidence', async () => {
    fetchMock.mockResolvedValue(
      new Response('{"evaluated":[]}', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    const res = await GET(
      new Request('http://localhost/api/moat/ranking?sector=Tech&min_confidence=0.5') as never,
    );
    expect(res.status).toBe(200);
    const url = fetchMock.mock.calls[0][0] as string;
    expect(url).toContain('format=json');
    expect(url).toContain('sector=Tech');
    expect(url).toContain('min_confidence=0.5');
  });

  it('backend caído: 502, nunca 404 disfrazado', async () => {
    fetchMock.mockRejectedValue(new Error('down'));
    const res = await GET(new Request('http://localhost/api/moat/ranking') as never);
    expect(res.status).toBe(502);
  });

  it('la página enlaza al proxy same-origin y el handler existe', () => {
    const page = readFileSync(
      join(process.cwd(), 'app/(root)/research/moat-ranking/page.tsx'),
      'utf-8',
    );
    expect(page).toContain('href="/api/moat/ranking?format=csv"');
    const route = readFileSync(join(process.cwd(), 'app/api/moat/ranking/route.ts'), 'utf-8');
    expect(route).toContain('export const GET');
  });
});

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { POST } from '@/app/api/client-errors/route';

const post = (body: string, headers: Record<string, string> = {}) =>
  POST(new Request('http://localhost/api/client-errors', { method: 'POST', body, headers }));

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe('POST /api/client-errors (relé público)', () => {
  it('reenvía el cuerpo al backend y devuelve su estado sin cuerpo', async () => {
    const res = await post('{"a":1}', { cookie: 'sesion=secreta', authorization: 'Bearer x' });
    expect(res.status).toBe(204);
    expect(await res.text()).toBe('');
    expect(res.headers.get('cache-control')).toBe('no-store');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/api\/client-errors$/);
    expect(init.body).toBe('{"a":1}');
    const sent = init.headers as Record<string, string>;
    expect(Object.keys(sent).map((k) => k.toLowerCase()).sort()).toEqual(['content-type']);
  });
  it('reenvía solo la última entrada de X-Forwarded-For', async () => {
    await post('{}', { 'x-forwarded-for': '6.6.6.6, 1.2.3.4' });
    const sent = (fetchMock.mock.calls[0] as [string, RequestInit])[1].headers as Record<string, string>;
    expect(sent['X-Forwarded-For']).toBe('1.2.3.4');
  });
  it.each([422, 429])('pasa el estado %i del backend', async (status) => {
    fetchMock.mockResolvedValue(new Response(null, { status, headers: status === 429 ? { 'Retry-After': '60' } : {} }));
    const res = await post('{}');
    expect(res.status).toBe(status);
    expect(res.headers.get('retry-after')).toBe(status === 429 ? '60' : null);
  });
  it('413 por Content-Length declarado, sin llamar al backend', async () => {
    const res = await post('{}', { 'content-length': String(9 * 1024) });
    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });
  it('413 por cuerpo real mayor de 8 KB, sin llamar al backend', async () => {
    const res = await post('x'.repeat(8 * 1024 + 1));
    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });
  it('8 KB exactos pasan', async () => {
    expect((await post('x'.repeat(8 * 1024))).status).toBe(204);
  });
  it('backend caído: 502 sin cuerpo', async () => {
    fetchMock.mockRejectedValue(new Error('down'));
    const res = await post('{}');
    expect(res.status).toBe(502);
    expect(await res.text()).toBe('');
  });
});

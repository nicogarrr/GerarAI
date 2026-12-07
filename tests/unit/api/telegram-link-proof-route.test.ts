import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { POST } from '@/app/api/telegram/link-proof/route';

const post = (body: string, headers: Record<string, string> = {}) =>
  POST(new Request('http://localhost/api/telegram/link-proof', { method: 'POST', body, headers }));

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue(
    new Response('{"status":"received"}', { status: 200, headers: { 'Content-Type': 'application/json' } }),
  );
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe('POST /api/telegram/link-proof (relay firmado Asistenta)', () => {
  it('reenvía cuerpo y cabeceras de firma intactos, sin cookies del cliente', async () => {
    const res = await post('{"token":"t","chat_id":"1"}', {
      cookie: 'sesion=secreta',
      authorization: 'Bearer x',
      'x-asistenta-timestamp': '1733500000',
      'x-asistenta-signature': 'firma-hmac',
    });
    expect(res.status).toBe(200);
    expect(await res.text()).toBe('{"status":"received"}');
    expect(res.headers.get('cache-control')).toBe('no-store');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/api\/telegram\/link-proof$/);
    expect(init.body).toBe('{"token":"t","chat_id":"1"}');
    const sent = init.headers as Record<string, string>;
    expect(Object.keys(sent).map((k) => k.toLowerCase()).sort()).toEqual([
      'content-type',
      'x-asistenta-signature',
      'x-asistenta-timestamp',
    ]);
    expect(sent['X-Asistenta-Timestamp']).toBe('1733500000');
    expect(sent['X-Asistenta-Signature']).toBe('firma-hmac');
  });
  it('propaga el estado y el cuerpo del upstream (422 de validación)', async () => {
    fetchMock.mockResolvedValue(new Response('{"detail":[]}', { status: 422 }));
    const res = await post('{}');
    expect(res.status).toBe(422);
    expect(await res.text()).toBe('{"detail":[]}');
  });
  it('la llamada al backend lleva señal de timeout', async () => {
    await post('{}');
    const init = (fetchMock.mock.calls[0] as [string, RequestInit])[1];
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });
  it('413 por Content-Length declarado, sin llamar al backend', async () => {
    const res = await post('{}', { 'content-length': String(9 * 1024) });
    expect(res.status).toBe(413);
    expect(await res.json()).toEqual({ error: 'Cuerpo demasiado grande.' });
    expect(fetchMock).not.toHaveBeenCalled();
  });
  it('413 por cuerpo real mayor de 8 KB, sin llamar al backend', async () => {
    const res = await post('x'.repeat(8 * 1024 + 1));
    expect(res.status).toBe(413);
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(fetchMock).not.toHaveBeenCalled();
  });
  it('8 KB exactos pasan', async () => {
    expect((await post('x'.repeat(8 * 1024))).status).toBe(200);
  });
  it('backend caído: 502', async () => {
    fetchMock.mockRejectedValue(new Error('down'));
    const res = await post('{}');
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ error: 'Motor no disponible.' });
  });
});

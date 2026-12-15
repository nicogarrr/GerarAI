import { NextResponse } from 'next/server';

import { researchIdentityHeaders } from '@/lib/auth/research-identity';

const BACKEND_URL = process.env.FMP_BACKEND_URL;

export type MemoMarkdown =
  | { ok: true; markdown: string; contentDisposition: string | null; draftVersion: string | null }
  | { ok: false; response: NextResponse };

/** Descarga firmada del memo Markdown canónico del backend (la identidad
 *  research nunca llega al navegador). Las rutas .md y .pdf compartían la
 *  validación del ticker, el 503 sin backend, la firma y el mapeo de
 *  errores; aquí viven una sola vez y cada ruta elige su query
 *  (published/draft) y su salida. */
export async function fetchMemoMarkdown(args: {
  tickerRaw: string;
  query: 'published=1' | 'draft=1' | 'published=1&pdf=1' | 'draft=1&pdf=1' | `draft=1&pdf=1&draft_version=${number}`;
  notFoundError: string;
  unavailableError: string;
}): Promise<MemoMarkdown> {
  const { tickerRaw, query, notFoundError, unavailableError } = args;
  if (!/^(?!\.+$)[A-Za-z0-9.^=-]{1,15}$/.test(tickerRaw)) {
    return { ok: false, response: NextResponse.json({ error: 'Ticker no valido' }, { status: 400 }) };
  }
  if (!BACKEND_URL) {
    return { ok: false, response: NextResponse.json({ error: 'Servicio no disponible ahora mismo' }, { status: 503 }) };
  }
  const path = `/api/thesis/${encodeURIComponent(tickerRaw.toUpperCase())}/memo.md`;
  const identity = await researchIdentityHeaders({ method: 'GET', path });
  // Sin techo ni catch, un motor colgado dejaba la descarga esperando para
  // siempre y un fallo de red salia como 500 generico de Next. 30 s: el
  // memo se compone en el backend, pero no es un calculo largo.
  let upstream: Response;
  try {
    upstream = await fetch(
      `${BACKEND_URL}/api/thesis/${encodeURIComponent(tickerRaw.toUpperCase())}/memo.md?${query}`,
      { headers: identity, cache: 'no-store', signal: AbortSignal.timeout(30_000) },
    );
  } catch {
    return { ok: false, response: NextResponse.json({ error: unavailableError }, { status: 503 }) };
  }
  if (!upstream.ok) {
    return {
      ok: false,
      response: NextResponse.json(
        { error: upstream.status === 404 ? notFoundError : unavailableError },
        { status: upstream.status },
      ),
    };
  }
  try {
    return { ok: true, markdown: await upstream.text(), contentDisposition: upstream.headers.get('content-disposition'), draftVersion: upstream.headers.get('x-thesis-draft-version') };
  } catch {
    return { ok: false, response: NextResponse.json({ error: unavailableError }, { status: 502 }) };
  }
}

import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextResponse } from 'next/server';
import { researchIdentityHeaders } from '@/lib/auth/research-identity';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { LOCALE_COOKIE, parseLocale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

const BACKEND_URL = process.env.FMP_BACKEND_URL ?? 'http://localhost:8000';
const EPUB_TYPE = 'application/epub+zip';
const OCF_MIMETYPE = Buffer.from(`mimetype${EPUB_TYPE}`);
const ZIP_END = Buffer.from([0x50, 0x4b, 0x05, 0x06]);

/** Comprueba el contenedor OCF sin inflar entradas ni reinterpretar el libro. */
function looksLikeEpub(buffer: ArrayBuffer): boolean {
  const bytes = Buffer.from(buffer);
  if (bytes.length < 30 + OCF_MIMETYPE.length + 22 ||
      bytes.readUInt32LE(0) !== 0x04034b50 ||
      bytes.readUInt16LE(8) !== 0 ||               // mimetype almacenado sin compresión
      bytes.readUInt32LE(18) !== EPUB_TYPE.length ||
      bytes.readUInt16LE(26) !== 'mimetype'.length ||
      bytes.readUInt16LE(28) !== 0 ||              // sin campo extra
      !bytes.subarray(30, 30 + OCF_MIMETYPE.length).equals(OCF_MIMETYPE)) {
    return false;
  }
  const end = bytes.lastIndexOf(ZIP_END, bytes.length - 22);
  if (end < 0 || end + 22 + bytes.readUInt16LE(end + 20) !== bytes.length) return false;
  const directory = bytes.readUInt32LE(end + 16);
  const size = bytes.readUInt32LE(end + 12);
  return directory >= 30 + OCF_MIMETYPE.length && size >= 46 && directory + size === end &&
    bytes.readUInt32LE(directory) === 0x02014b50 &&
    bytes.subarray(directory, end).includes('META-INF/container.xml');
}

type RouteContext = { params: Promise<{ ticker: string }> };

/**
 * Proxy same-origin para descargar el EPUB de la tesis.
 * El navegador no puede firmar la identidad Research OS, así que esta
 * route la firma en servidor y retransmite el binario del data-engine.
 */
async function getHandler(request: Request, { params }: RouteContext) {
  await requireAuthenticatedUser();
  const localeCookie = request.headers.get('cookie')?.match(new RegExp(`(?:^|;\\s*)${LOCALE_COOKIE}=([^;]+)`))?.[1];
  const t = createTranslator(parseLocale(localeCookie ? decodeURIComponent(localeCookie) : undefined));
  const { ticker } = await params;
  const clean = ticker.trim().toUpperCase();
  if (!clean || clean.length > 20) {
    return NextResponse.json({ detail: 'Ticker inválido' }, { status: 400 });
  }
  const encoded = encodeURIComponent(clean);
  const selections = new URL(request.url).searchParams.getAll('published');
  if (selections.length > 1 || (selections.length === 1 && !/^(?:0|1|true|false)$/i.test(selections[0]))) {
    return NextResponse.json({ code: 'INVALID_PUBLISHED_SELECTION' }, { status: 400 });
  }
  const published = /^(?:1|true)$/i.test(selections[0] ?? '');
  const query = published ? '?published=1' : '';

  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}/api/thesis/${encoded}/epub${query}`, {
      headers: await researchIdentityHeaders({
        method: 'GET',
        path: `/api/thesis/${encoded}/epub`,
      }),
      cache: 'no-store',
      // A16 rendimiento: mismo plazo que el proxy zip (45 s); sin el, un
      // backend colgado retenia la descarga del EPUB sin limite.
      signal: AbortSignal.timeout(45_000),
    });
  } catch {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }

  if (upstream.status === 404) {
    return NextResponse.json({ detail: 'No thesis for ticker' }, { status: 404 });
  }
  if (!upstream.ok) {
    return NextResponse.json(
      { detail: `EPUB export failed (${upstream.status})` },
      { status: upstream.status },
    );
  }

  // Un backend anterior puede ignorar la consulta y responder con un borrador.
  if (published && upstream.headers.get('x-thesis-export-selection') !== 'published') {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }
  const contentType = upstream.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase();
  if (upstream.status !== 200 || contentType !== EPUB_TYPE) {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }

  // El plazo también cubre la lectura del cuerpo: si vence a mitad del
  // EPUB, arrayBuffer() rechaza y debe salir 502 (como en zip-proxy), no 500.
  let buffer: ArrayBuffer;
  try {
    buffer = await upstream.arrayBuffer();
  } catch {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }
  if (!looksLikeEpub(buffer)) {
    return NextResponse.json({ detail: t('errors.relay.researchEngineUnavailable') }, { status: 502 });
  }
  // La marca visible del fichero la fija el frontend (override), no el backend.
  const disposition = `attachment; filename="gerarai-thesis-${encoded}.epub"`;
  return new NextResponse(buffer, {
    headers: {
      'content-type': EPUB_TYPE,
      'content-disposition': disposition,
    },
  });
}

export const GET = withAuthErrors(getHandler);

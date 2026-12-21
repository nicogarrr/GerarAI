import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextRequest, NextResponse } from 'next/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { LOCALE_COOKIE, negotiateLocale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { buildMemoPdf } from '@/lib/thesis/memo-pdf';
import { fetchMemoMarkdown } from '@/lib/thesis/fetch-memo';

const PDF_UNAVAILABLE = 'PDF no disponible';

/**
 * PDF de lectura de la tesis PUBLICADA. Mismo contrato que el .md: el
 * backend compone el memo canonico (published=1) y aqui solo se maqueta;
 * un borrador nunca lleva cifras ni margen (404 si no hay publicada).
 */
async function getHandler(
  request: NextRequest,
  { params }: { params: Promise<{ ticker: string }> },
) {
  await requireAuthenticatedUser();
  const { ticker } = await params;
  const search = request.nextUrl.searchParams;
  const draft = search.get('draft') === '1';
  const rawVersions = search.getAll('draft_version');
  const rawVersion = rawVersions[0];
  if (rawVersions.length > 1 || (rawVersion !== undefined &&
    (!draft || search.getAll('draft').length !== 1 || !/^[1-9]\d{0,9}$/.test(rawVersion) || Number(rawVersion) > 2_147_483_647))) {
    return NextResponse.json({ error: 'Versión de borrador no válida' }, { status: 400 });
  }
  const draftVersion = rawVersion === undefined ? null : Number(rawVersion);
  const publishedDraftError = draftVersion === null ? undefined
    : createTranslator(negotiateLocale(request.cookies.get(LOCALE_COOKIE)?.value))('research.thesisExport.draftAlreadyPublished');
  const memo = await fetchMemoMarkdown({
    tickerRaw: ticker,
    // pdf=1: el backend incrusta los metadatos de portada (KPIs/escenarios).
    query: draftVersion !== null ? `draft=1&pdf=1&draft_version=${draftVersion}` : draft ? 'draft=1&pdf=1' : 'published=1&pdf=1',
    notFoundError: draft ? 'Aún no hay ninguna tesis de este ticker' : 'Aún no hay ninguna tesis publicada de este ticker',
    unavailableError: PDF_UNAVAILABLE,
    publishedDraftError,
  });
  if (!memo.ok) return memo.response;
  // Un backend anterior puede ignorar el parámetro. No conviertas «último»
  // en el PDF nombrado sin el recibo del memo exacto.
  if (draftVersion !== null && memo.draftVersion !== String(draftVersion)) {
    return NextResponse.json({ error: 'No se pudo verificar la versión del borrador. Actualiza la ficha.' }, { status: 409 });
  }
  const markdown = memo.markdown;
  if (memo.contentType !== 'text/markdown' || !markdown.trim()) {
    return NextResponse.json({ error: PDF_UNAVAILABLE }, { status: 502 });
  }
  const englishMemo = markdown.startsWith('# Thesis memo');
  // Informe completo: portada con KPIs/escenarios e indice con paginas reales.
  const pdf = await buildMemoPdf(markdown, {
    cover: true,
    toc: true,
    locale: englishMemo ? 'en' : 'es',
  });
  // «Versión N» (castellano) o «Version N» (memo en inglés, Ajustes).
  const version = draftVersion ?? markdown.match(/^Versi[oó]n (\d+)/m)?.[1];
  // Memo en inglés (Ajustes): el nombre del fichero también («thesis-…-draft»).
  const english = markdown.startsWith('# Thesis memo');
  const prefix = english ? 'thesis' : 'tesis';
  const draftSuffix = draft ? (english ? '-draft' : '-borrador') : '';
  const filename = `${prefix}-${ticker.toLowerCase()}${version ? `-v${version}` : ''}${draftSuffix}.pdf`;
  return new NextResponse(new Uint8Array(pdf), {
    status: 200,
    headers: {
      'Content-Type': 'application/pdf',
      'Content-Disposition': `attachment; filename="${filename}"`,
      'Cache-Control': 'no-store',
    },
  });
}

export const GET = withAuthErrors(getHandler);

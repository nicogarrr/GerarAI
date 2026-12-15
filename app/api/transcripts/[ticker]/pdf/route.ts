import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextRequest, NextResponse } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { LOCALE_COOKIE, parseLocale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { fetchLatestTranscript } from '@/lib/transcripts/fetch-transcript';
import { buildTranscriptPdf } from '@/lib/transcripts/transcript-pdf';

/**
 * PDF limpio de la ultima transcripcion oficial del ticker (hablantes y
 * fuente en el documento). 404 si el ticker no tiene transcripcion.
 */
async function getHandler(
  request: NextRequest,
  { params }: { params: Promise<{ ticker: string }> },
) {
  await requireAuthenticatedUser();
  // Idioma: la cookie de Ajustes → Idioma si el navegador la lleva; si no, español.
  const t = createTranslator(parseLocale(request.cookies.get(LOCALE_COOKIE)?.value));
  const { ticker } = await params;
  const result = await fetchLatestTranscript({
    tickerRaw: ticker,
    notFoundError: t('research.transcriptsPdf.noTranscript'),
    unavailableError: t('research.transcriptsPdf.pdfUnavailable'),
    invalidTickerError: t('research.transcriptsPdf.invalidTicker'),
    backendDownError: t('research.transcriptsPdf.pdfUnavailable'),
  });
  if (!result.ok) return result.response;
  const pdf = await buildTranscriptPdf(result.transcript, {
    footerDisclaimer: t('research.transcriptsPdf.footerDisclaimer'),
  });
  // Content-Disposition es una cabecera HTTP (latin-1): el periodo llega del
  // backend y puede traer comillas, saltos de linea o unicode; cualquier cosa
  // fuera de [A-Za-z0-9._-] se sustituye para no romper la cabecera (500).
  const safePart = (value: string) => value.replace(/[^A-Za-z0-9._-]/g, '_') || 'latest';
  const filename = `transcripcion-${safePart(ticker.toLowerCase())}-${safePart(result.transcript.period || 'latest')}.pdf`;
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

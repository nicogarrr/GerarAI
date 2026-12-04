import { withAuthErrors } from '@/lib/auth/route-auth';
import { NextRequest, NextResponse } from 'next/server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { fetchLatestTranscript } from '@/lib/transcripts/fetch-transcript';
import { buildTranscriptPdf } from '@/lib/transcripts/transcript-pdf';

/**
 * PDF limpio de la ultima transcripcion oficial del ticker (hablantes y
 * fuente en el documento). 404 si el ticker no tiene transcripcion.
 */
async function getHandler(
  _request: NextRequest,
  { params }: { params: Promise<{ ticker: string }> },
) {
  await requireAuthenticatedUser();
  const { ticker } = await params;
  const result = await fetchLatestTranscript({
    tickerRaw: ticker,
    notFoundError: 'Aún no hay ninguna transcripción de este ticker',
    unavailableError: 'PDF no disponible',
  });
  if (!result.ok) return result.response;
  const pdf = await buildTranscriptPdf(result.transcript);
  const filename = `transcripcion-${ticker.toLowerCase()}-${result.transcript.period || 'latest'}.pdf`;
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

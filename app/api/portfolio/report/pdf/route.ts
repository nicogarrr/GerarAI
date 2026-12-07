import { NextResponse } from 'next/server';

import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getPortfolioSummary, getPortfolioTearsheet } from '@/lib/actions/portfolio.actions';
import { buildPortfolioReportMarkdown } from '@/lib/portfolio/report-markdown';
import { getLocale, getT } from '@/lib/i18n/server';
import { buildMemoPdf } from '@/lib/thesis/memo-pdf';

/**
 * Informe de cartera en PDF con los datos que la pantalla ya muestra (mismo
 * resumen y tearsheet, misma caché). Sin el resumen no hay informe: 503, nunca
 * un PDF con ceros. El tearsheet es opcional: sin él, la sección dice
 * «historial insuficiente».
 */
async function getHandler() {
  const user = await requireAuthenticatedUser();
  let summary: Awaited<ReturnType<typeof getPortfolioSummary>>;
  try {
    summary = await getPortfolioSummary(user.id);
  } catch (error) {
    console.error('[portfolio-report] summary failed', error);
    const t = await getT();
    return NextResponse.json({ error: t('portfolio.report.unavailable') }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
  }
  const tearsheet = await getPortfolioTearsheet(user.id);
  const now = new Date();
  const locale = await getLocale();
  const pdf = await buildMemoPdf(buildPortfolioReportMarkdown(summary, tearsheet, now, locale), { locale });
  return new NextResponse(new Uint8Array(pdf), {
    status: 200,
    headers: {
      'Content-Type': 'application/pdf',
      'Content-Disposition': `attachment; filename="informe-cartera-${now.toISOString().slice(0, 10)}.pdf"`,
      'Cache-Control': 'no-store',
    },
  });
}

export const GET = withAuthErrors(getHandler);

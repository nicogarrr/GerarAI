import { NextResponse } from 'next/server';

import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getTaxReport } from '@/lib/actions/taxes.actions';
import { getLocale, getT } from '@/lib/i18n/server';
import { buildTaxReportMarkdown } from '@/lib/taxes/report-markdown';
import { buildMemoPdf } from '@/lib/thesis/memo-pdf';

/**
 * Informe fiscal del ejercicio en PDF para el usuario o su gestor, con las
 * mismas cifras que /taxes. Sin informe no hay PDF: 503, nunca un PDF con
 * ceros. Orientativo: no presenta nada ante la AEAT.
 */
async function getHandler(_req: Request, { params }: { params: Promise<{ year: string }> }) {
    await requireAuthenticatedUser();
    const { year: raw } = await params;
    const t = await getT();
    // Lista blanca como /api/export/[year]: parseInt aceptaba '2026abc'.
    if (!/^\d{4}$/.test(raw)) {
        return NextResponse.json({ error: t('taxes.pdf.unavailable') }, { status: 400, headers: { 'Cache-Control': 'no-store' } });
    }
    const year = Number(raw);
    if (year < 2000 || year > 2200) {
        return NextResponse.json({ error: t('taxes.pdf.unavailable') }, { status: 400, headers: { 'Cache-Control': 'no-store' } });
    }
    let report;
    try {
        report = await getTaxReport(year);
    } catch (error) {
        console.error('[tax-report-pdf] report failed', error);
        return NextResponse.json({ error: t('taxes.pdf.unavailable') }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
    }
    // BCF-10: el GET del informe ya no calcula al vuelo; sin informe
    // generado (summary ausente) no hay PDF con cifras que entregar.
    if (!report || typeof report.summary !== 'object' || report.summary === null) {
        return NextResponse.json({ error: t('taxes.pdf.unavailable') }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
    }
    const locale = await getLocale();
    const pdf = await buildMemoPdf(buildTaxReportMarkdown(report, year, locale), { locale });
    return new NextResponse(new Uint8Array(pdf), {
        status: 200,
        headers: {
            'Content-Type': 'application/pdf',
            'Content-Disposition': `attachment; filename="informe-renta-${year}.pdf"`,
            'Cache-Control': 'no-store',
        },
    });
}

export const GET = withAuthErrors(getHandler);

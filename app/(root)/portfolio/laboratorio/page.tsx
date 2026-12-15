import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { ArrowLeft } from 'lucide-react';

import LaboratorioP13 from '@/components/portfolio/LaboratorioP13';
import { ExperienceLevelLink, PlainSummary } from '@/components/ui/experience-mode';
import BackendOffline from '@/components/system/BackendOffline';
import { Button } from '@/components/ui/button';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';
import { getDiferenciadoresSpec } from '@/lib/actions/diferenciadores.actions';
import {
    getPortfolioSummary,
    getPortfolioTransactions,
} from '@/lib/actions/portfolio.actions';
import {
    getResearchChangesWorkspace,
    getResearchThesisTickers,
    getResearchThesisWorkspace,
    getResearchTtm,
} from '@/lib/actions/research.actions';
import { getKnowledgeLibrary } from '@/lib/actions/research-tools.actions';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { isDiferenciadoresP13Enabled } from '@/lib/config/diferenciadores';
import { getT } from '@/lib/i18n/server';
import {
    criticaDesdeTesis,
    diarioDesdeJournal,
    documentosDesdeBiblioteca,
    entradaExpectativasDesdeTtm,
    fundamentalesDesdeTtm,
    movimientosDesdeTransacciones,
    serieDesdeBarras,
} from '@/lib/diferenciadores/adaptadores';
import {
    ESTADO_VACIO,
    parseDiferenciadoresSpec,
} from '@/lib/diferenciadores/persistencia';

export const dynamic = 'force-dynamic';
export const revalidate = 0;
export const maxDuration = 60;

export async function generateMetadata(): Promise<Metadata> {
    const ti = await getT();
    return {
        title: ti('portfolio.laboratorio.metaTitle'),
        description: ti('portfolio.laboratorio.metaDescription'),
    };
}

function mesDe(fecha: Date): string {
    return fecha.toISOString().slice(0, 7);
}

export default async function LaboratorioPage(
    { searchParams }: { searchParams: Promise<{ empresa?: string }> },
) {
    if (!isDiferenciadoresP13Enabled()) notFound();
    const ti = await getT();
    let userId: string;
    try {
        userId = (await requireAuthenticatedUser()).id;
    } catch {
        return redirectToSignIn();
    }
    const { empresa: empresaParam } = await searchParams;

    let summary: Awaited<ReturnType<typeof getPortfolioSummary>>;
    try {
        summary = await getPortfolioSummary(userId);
    } catch (error) {
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature={ti('portfolio.laboratorio.title')} retryHref="/portfolio/laboratorio" />;
        }
        throw error;
    }

    const holdings = summary.holdings.map((h) => ({
        symbol: h.symbol,
        value: h.value,
        currentPrice: h.currentPrice,
    }));
    const porValor = [...holdings]
        .filter((h) => h.value !== null && h.value > 0)
        .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

    // Lecturas tolerantes: un fallo apaga su sección, nunca la página.
    const [transacciones, spec, biblioteca, tesisTickers] = await Promise.all([
        getPortfolioTransactions(userId).catch(() => []),
        getDiferenciadoresSpec(),
        getKnowledgeLibrary().catch(() => null),
        getResearchThesisTickers().catch(() => null),
    ]);
    const estadoInicial = parseDiferenciadoresSpec(spec) ?? ESTADO_VACIO;

    const empresasDisponibles = [...new Set([
        ...porValor.map((h) => h.symbol.toUpperCase()),
        ...(tesisTickers ?? []).map((t) => t.toUpperCase()),
    ])].slice(0, 12);
    const empresaTicker = (empresaParam?.trim().toUpperCase()
        && empresasDisponibles.includes(empresaParam.trim().toUpperCase())
        ? empresaParam.trim().toUpperCase()
        : empresasDisponibles[0]) ?? null;

    const series = (await Promise.all(porValor.slice(0, 6).map(async (h) => {
        try {
            const historial = await getCompanyChartHistory(h.symbol.toUpperCase(), '1A');
            return { ticker: h.symbol.toUpperCase(), puntos: serieDesdeBarras(historial.bars) };
        } catch {
            return { ticker: h.symbol.toUpperCase(), puntos: [] };
        }
    }))).filter((s) => s.puntos.length >= 2);

    let empresa: React.ComponentProps<typeof LaboratorioP13>['empresa'] = null;
    if (empresaTicker) {
        const [ttm, cambios, workspace] = await Promise.all([
            getResearchTtm(empresaTicker).catch(() => null),
            getResearchChangesWorkspace(empresaTicker).catch(() => null),
            getResearchThesisWorkspace(empresaTicker).catch(() => null),
        ]);
        const metricas = ttm?.metrics ?? [];
        const holding = holdings.find((h) => h.symbol.toUpperCase() === empresaTicker);
        const tesis = workspace?.thesis ?? null;
        const riesgos = (workspace?.sections ?? [])
            .filter((s) => /riesg|risk/i.test(`${s.section_key} ${s.title}`))
            .flatMap((s) => s.body.split('\n').map((l) => l.replace(/^[-*•\s]+/, '').trim()).filter(Boolean))
            .slice(0, 10);
        const pesoTotal = porValor.reduce((suma, h) => suma + (h.value ?? 0), 0);
        empresa = {
            ticker: empresaTicker,
            fundamentales: fundamentalesDesdeTtm(empresaTicker, metricas),
            expectativas: entradaExpectativasDesdeTtm(holding?.currentPrice ?? null, metricas, 0.09),
            critica: tesis || (workspace?.claims.length ?? 0) > 0
                ? criticaDesdeTesis({
                    ticker: empresaTicker,
                    afirmaciones: workspace?.claims ?? [],
                    riesgos,
                    valorEstimado: tesis?.expected_value ? Number(tesis.expected_value) : null,
                    precio: holding?.currentPrice ?? (tesis?.current_price ? Number(tesis.current_price) : null),
                    pesoEnCartera: holding?.value && pesoTotal > 0 ? holding.value / pesoTotal : undefined,
                    condicionSalida: tesis?.invalidation_criteria?.[0] ?? null,
                    ultimaRevision: tesis?.created_at ?? null,
                })
                : null,
            diarioJournal: diarioDesdeJournal(empresaTicker, cambios?.decisions ?? []),
        };
    }

    const ahora = new Date();
    const mesAnteriorFecha = new Date(Date.UTC(ahora.getUTCFullYear(), ahora.getUTCMonth() - 1, 1));

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6">
            <header className="border-b border-gray-800 pb-5">
                <Button asChild className="mb-4" size="sm" variant="ghost">
                    <Link href="/portfolio">
                        <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.laboratorio.back')}
                    </Link>
                </Button>
                <h1 className="text-3xl font-bold text-gray-100">{ti('portfolio.laboratorio.title')}</h1>
                <div className="mt-3 flex flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:items-start">
                    <div className="w-full min-w-0 max-w-3xl flex-1">
                        <PlainSummary nextStep={ti('portfolio.laboratorio.plainNext')}>
                            {ti('portfolio.laboratorio.intro')}
                        </PlainSummary>
                    </div>
                    <ExperienceLevelLink className="self-start" />
                </div>
            </header>
            <LaboratorioP13
                baseCurrency={summary.baseCurrency}
                holdings={holdings}
                valorTotal={summary.totalValue}
                movimientos={movimientosDesdeTransacciones(transacciones)}
                mesActual={mesDe(ahora)}
                mesAnterior={mesDe(mesAnteriorFecha)}
                hoy={ahora.toISOString().slice(0, 10)}
                series={series}
                documentos={documentosDesdeBiblioteca(biblioteca?.documents ?? [])}
                documentoTotal={biblioteca?.documentTotal ?? 0}
                empresasDisponibles={empresasDisponibles}
                empresa={empresa}
                estadoInicial={estadoInicial}
            />
        </main>
    );
}

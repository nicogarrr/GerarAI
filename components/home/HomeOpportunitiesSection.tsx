'use client';
import { useState, type ReactNode } from 'react';
import { isValidCurrencyCode } from '@/lib/format';
import {
    DCF_CANDIDATE_LIMIT,
    dcfScopeNote,
    type DcfScope,
} from '@/lib/overview/dcf-candidates';
import { ArrowRight, Gem } from 'lucide-react';
import IntentLink from '@/components/layout/IntentLink';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { fairValueLabelText } from '@/lib/portfolio/holding-signals';
import { safetyMarginFromUpside } from '@/lib/research/fair-value-gap';
import { researchHref } from '@/lib/research/research-href';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { HomeOpportunity } from '@/lib/actions/home-overview.actions';
import { InlineSectionError, SectionSkeleton } from './home-section-states';

/**
 * Oportunidades por valor intrínseco de /inicio, en chunk propio
 * (auditoria-3, hueco P1 nº 10, §2.1.2).
 *
 * Es la sección más cara del inicio y va bajo el pliegue: su sondeo DCF
 * tarda ~7 s (medido en prod, 31-oct-2026) y su JS (valor justo canónico,
 * helpers DCF) no tiene por qué viajar en la primera carga. El padre la
 * carga con next/dynamic(ssr:false) y solo la monta cuando la lectura
 * termina con error o con candidatas; mientras carga, o sin candidatas y
 * sin error, el bloque no se pinta (así no aparece y desaparece): una
 * tarjeta que solo dice «ninguna» no aporta. La lectura sigue viviendo
 * en useHomeSections, no aquí: este componente solo pinta.
 */

/** Fichas de oportunidad que caben en la mirada del inicio. El bloque es el
 *  más caro (2 server actions por candidata) y la lista completa, con filtros,
 *  es /screener: 3 reachan para decidir por dónde mirar. Cuando se recorta se
 *  declara cuántas se dejan fuera. */
const OPPORTUNITY_TILE_LIMIT = 3;

interface HomeOpportunitiesSectionProps {
    opportunities: HomeOpportunity[];
    dcfScope: DcfScope | null;
    loading: boolean;
    error: string | null;
    minMarketCap: number;
    onRetry: () => void;
    /** Reintento manual en curso: el botón se ve reintentando. */
    retrying?: boolean;
}

export default function HomeOpportunitiesSection({ opportunities, dcfScope, loading, error, minMarketCap, onRetry, retrying = false }: HomeOpportunitiesSectionProps) {
    const t = useT();
    const { formatCompact, formatMarketDate, formatNumber, formatPercent, formatPrice, na: NA } = useFormat();
    const locale = useLocale();
    const [expanded, setExpanded] = useState(false);
    const visibleOpportunities = expanded ? opportunities : opportunities.slice(0, OPPORTUNITY_TILE_LIMIT);

    // Cadena de ifs en vez de ternarios anidados en JSX: el texto `) : error ? (`
    // entre etiquetas lo cuenta la heurística de check-i18n como copy en español.
    let content: ReactNode = null;
    if (loading) {
        content = <SectionSkeleton rows={2} />;
    } else if (error) {
        content = <InlineSectionError message={error} onRetry={onRetry} retrying={retrying} details={{ href: '/screener', label: t('home.opportunities.refine') }} />;
    } else if (opportunities.length > 0) {
        content = (
            <>
                <p className="mb-4 text-xs text-gray-500">
                    {dcfScopeNote(
                        t,
                        dcfScope ?? { probed: DCF_CANDIDATE_LIMIT, evaluated: DCF_CANDIDATE_LIMIT, failed: 0 },
                        formatCompact(minMarketCap, { maximumFractionDigits: 0 }),
                    )}
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    {visibleOpportunities.map((op) => {
                        const priceLabel = isValidCurrencyCode(op.currency) ? t('home.opportunities.price') : t('home.opportunities.priceUnknownCurrency', { na: NA });
                        // Sesión del precio junto a él: las tarjetas mezclan mercados
                        // y un cierre de ayer no puede leerse como precio de hoy.
                        const priceSession = op.priceKind === 'close'
                            ? (op.priceAsOf ? t('home.watchlist.close', { date: formatMarketDate(op.priceAsOf) }) : t('home.watchlist.closeNoDate'))
                            : op.priceAsOf ? t('researchShared.sessionDate', { date: formatMarketDate(op.priceAsOf) }) : null;
                        return (
                            <IntentLink key={op.symbol} href={researchHref(op.symbol, '?view=valoracion')}>
                                <div className="surface-card p-4 bg-surface-1 rounded-xl border border-gray-700/30 hover:border-purple-500/50 hover:bg-surface-2 transition-colors group">
                                    <div className="flex justify-between items-start mb-2">
                                        <div>
                                            <h3 className="font-bold text-white group-hover:text-purple-400 transition-colors">{op.symbol}</h3>
                                            <p className="text-xs text-gray-400 tabular-nums">
                                                {priceLabel}: {isValidCurrencyCode(op.currency) ? formatPrice(op.price, op.currency) : formatNumber(op.price)}{priceSession ? ` · ${priceSession}` : ''}
                                            </p>
                                        </div>
                                        {/* Potencial solo con valor publicable: una respuesta
                                            cacheada con orientativo no pinta % ni barra. */}
                                        {(op.publishable ?? !op.orientation) ? (
                                        <Badge className="border-good/30 bg-good/10 text-good tabular-nums">
                                            {t('home.opportunities.potential', { value: formatPercent(op.upside, { fromRatio: false, digits: 1, signDisplay: 'always' }) })}
                                        </Badge>
                                        ) : null}
                                    </div>
                                    {(op.publishable ?? !op.orientation) ? (
                                    <div className="w-full bg-gray-800 h-1.5 rounded-full mt-2 overflow-hidden">
                                        <div
                                            className="h-full bg-gradient-to-r from-good-strong to-good"
                                            style={{ width: `${Math.min(op.upside, 100)}%` }}
                                        />
                                    </div>
                                    ) : null}
                                    {(op.publishable ?? !op.orientation) && safetyMarginFromUpside(op.upside / 100) !== null ? (
                                    <p className="mt-2 text-xs text-gray-400 tabular-nums">
                                        {t('home.opportunities.marginOfSafety', { value: formatPercent(safetyMarginFromUpside(op.upside / 100) ?? 0, { digits: 1, signDisplay: 'always' }) })}
                                    </p>
                                    ) : null}
                                    <CanonicalFairValueInline
                                        align="right"
                                        asOf={op.fairValueAsOf ?? null}
                                        className="mt-2"
                                        compact
                                        currency={op.fairValueCurrency ?? null}
                                        label={op.fairValueLabel ? t('home.opportunities.source', { label: fairValueLabelText(op.fairValueLabel, locale) }) : null}
                                        locale={locale}
                                        publishable={op.publishable ?? !op.orientation}
                                        source={op.fairValueSource ?? null}
                                        stale={op.stale ?? false}
                                        unknownCurrencyText={t('home.opportunities.fairUnknown', { na: NA, value: formatNumber(op.fairValue) })}
                                        value={op.fairValue}
                                        warnings={op.fairValueWarnings}
                                    />
                                </div>
                            </IntentLink>
                        );
                    })}
                </div>
                {/* Recortar la parrilla no puede callar lo que queda fuera. */}
                {opportunities.length > OPPORTUNITY_TILE_LIMIT && (
                    <div className="mt-4 text-sm">
                        {!expanded && <p className="text-gray-400">{t('home.opportunities.topN', { limit: OPPORTUNITY_TILE_LIMIT, total: opportunities.length })}</p>}
                        <button type="button" className="min-h-11 text-teal-300 underline underline-offset-2"
                            aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
                            {expanded ? t('home.opportunities.collapse') : t('home.opportunities.expand')}
                        </button>
                    </div>
                )}
            </>
        );
    }

    return (
        <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-x-2 pb-2 border-b border-gray-700/50">
                <CardTitle as="h2" className="text-lg text-gray-100 flex items-center gap-2">
                    <Gem aria-hidden="true" className="h-5 w-5 text-purple-400" />
                    {t('home.opportunities.title')}
                </CardTitle>
                <IntentLink href="/screener" className="inline-flex min-h-[44px] items-center gap-1 px-2 -mr-2 text-purple-400 hover:text-purple-300 text-sm transition-colors">
                    <span className="whitespace-nowrap">{t('home.opportunities.refine')}</span> <ArrowRight aria-hidden="true" className="w-4 h-4 shrink-0" />
                </IntentLink>
            </CardHeader>
            <CardContent className="pt-4">{content}</CardContent>
        </Card>
    );
}

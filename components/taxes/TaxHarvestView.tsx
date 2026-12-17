'use client';

import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import { useFormat, useT } from '@/lib/i18n/client';
import type { TaxRecord } from '@/lib/actions/taxes.actions';

type HarvestCandidate = {
    ticker: string;
    quantity: number;
    currency: string;
    price_native: number;
    price_date: string;
    price_source: string;
    price_stale: boolean;
    proceeds_eur: number;
    cost_eur: number;
    latent_loss_eur: number;
    blocked_loss_eur: number;
    computable_loss_eur: number;
    blocked_quantity: number;
    repurchase_deadline: string;
    fully_blocked?: boolean;
};

type HarvestSinDatos = { ticker: string; reason: string };

function asRecord(value: unknown): TaxRecord | null {
    return value && typeof value === 'object' && !Array.isArray(value)
        ? (value as TaxRecord)
        : null;
}

function asNumber(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function asString(value: unknown): string | null {
    return typeof value === 'string' ? value : null;
}

function asCandidates(value: unknown): HarvestCandidate[] {
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is HarvestCandidate => {
        const row = asRecord(item);
        return row !== null && typeof row.ticker === 'string';
    });
}

function asSinDatos(value: unknown): HarvestSinDatos[] {
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is HarvestSinDatos => {
        const row = asRecord(item);
        return row !== null && typeof row.ticker === 'string' && typeof row.reason === 'string';
    });
}

function asTickers(value: unknown): string[] {
    if (!Array.isArray(value)) return [];
    return value
        .map((item) => asString(asRecord(item)?.ticker))
        .filter((ticker): ticker is string => ticker !== null);
}

/** Vista de solo lectura del escaneo de cosecha fiscal. */
export default function TaxHarvestView({
    harvest,
    year,
    force,
    onForce,
}: {
    harvest: TaxRecord | null;
    year: number;
    force: boolean;
    /** En /taxes recalcula dentro de la pestaña; /taxes/cosecha lo hace por URL. */
    onForce?: () => void;
}) {
    const t = useT();
    const f = useFormat();
    const eur = (value: number | null): string => (value === null ? '—' : f.formatMoney(value, 'EUR'));

    if (!harvest) {
        return (
            <div role="status" className="rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
                {t('taxes.noReport')}
            </div>
        );
    }

    if (harvest.available === false) {
        return (
            <div role="status" className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                <h2 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.outOfSeasonTitle')}</h2>
                <p className="mt-1 text-sm text-gray-400">{t('taxes.harvest.outOfSeasonBody')}</p>
                {typeof harvest.next_season === 'string' ? (
                    <p className="mt-1 text-sm text-gray-400">
                        {t('taxes.harvest.outOfSeasonNext', { date: f.formatUserDate(harvest.next_season) })}
                    </p>
                ) : null}
                {onForce ? (
                    <button
                        type="button"
                        onClick={onForce}
                        className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20"
                    >
                        {t('taxes.harvest.forceButton')}
                    </button>
                ) : (
                    <Link
                        href="/taxes/cosecha?force=1"
                        className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20"
                    >
                        {t('taxes.harvest.forceButton')}
                    </Link>
                )}
            </div>
        );
    }

    // El motor publica un día fiscal (YYYY-MM-DD), no un instante.
    const asOf = asString(harvest.as_of);
    const cutoff = asOf && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(asOf)
        ? f.formatUserDate(asOf, undefined, String(year))
        : String(year);
    const realized = asRecord(harvest.realized);
    const yearEnd = asRecord(harvest.year_end);
    const savingBand = asRecord(harvest.saving_band_eur);
    const candidates = asCandidates(harvest.candidates);
    const sinDatos = asSinDatos(harvest.sin_datos);
    const repurchaseExclusions = [...new Map(
        asSinDatos(harvest.repurchase_cases_excluded).map((item) => [item.ticker, item] as const),
    ).values()];
    const repurchaseExclusionReason = (reason: string): string => {
        switch (reason) {
            case 'wash_sale_pending_classification':
                return t('taxes.harvest.repurchasePendingClassification');
            case 'wash_sale_rule_not_supported_by_harvest':
                return t('taxes.harvest.repurchaseWindowUnsupported');
            default:
                return t('taxes.harvest.repurchaseReasonUnavailable');
        }
    };
    const sinPerdidaTickers = asTickers(harvest.sin_perdida_latente);
    // Optimizador (P9): subconjunto que cubre la ganancia compensable sin
    // sobre-cosechar. Si no está disponible, el motivo ya se explica arriba
    // (escenario fiscal no disponible): no se duplica el aviso.
    const optimizer = asRecord(harvest.optimizer);
    const optimizerSelected = optimizer?.available === true && Array.isArray(optimizer.selected)
        ? optimizer.selected.flatMap((item) => {
            const row = asRecord(item);
            const ticker = asString(row?.ticker);
            const loss = asNumber(row?.computable_loss_eur);
            return ticker && loss !== null ? [{ ticker, loss }] : [];
        })
        : [];
    const optimizerNotNeeded = optimizer?.available === true ? asTickers(optimizer.not_needed_this_year) : [];

    return (
        <div className="flex flex-col gap-6">
            <section aria-label={t('taxes.harvest.realizedTitle')} className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                <h2 className="flex items-center gap-1 text-sm font-semibold text-gray-100">{t('taxes.harvest.realizedTitle')}<InfoTip label={t('taxes.harvest.disclaimerTitle')}><p className="font-semibold text-gray-100">{t('taxes.harvest.disclaimerTitle')}</p><p>{t('taxes.harvest.guideDisclaimer')}</p></InfoTip></h2>
                <p className="mt-0.5 text-xs text-gray-500">
                    {t('taxes.harvest.asOf', { date: cutoff })}
                    {force ? ` · ${t('taxes.harvest.forcedNote')}` : ''}
                </p>
                <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.realizedNet')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(realized?.net_gyp_base))}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.priorLossesApplied')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(realized?.prior_losses_applied_base))}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.compensable')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(realized?.compensable_gains_base))}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.pendingLosses')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(realized?.pending_losses_remaining_base))}</dd>
                    </div>
                </dl>
                {yearEnd && typeof yearEnd.days_left === 'number' && typeof yearEnd.sell_by === 'string' ? (
                    <p role="status" className="mt-2 text-sm text-gray-300">
                        {t('taxes.harvest.yearEnd', { days: yearEnd.days_left, date: f.formatUserDate(yearEnd.sell_by) })}
                    </p>
                ) : null}
                {typeof realized?.expiring_carryforward_base === 'number' && realized.expiring_carryforward_base > 0 ? (
                    <p role="status" className="mt-2 text-sm text-gray-300">
                        {t('taxes.harvest.expiringCarry', { amount: eur(realized.expiring_carryforward_base) })}
                    </p>
                ) : null}
                {realized?.loss_compensation_estimativo === true ? (
                    <p className="mt-2 text-xs text-gray-500">{t('taxes.harvest.lossEstimative')}</p>
                ) : null}
                {harvest.fiscal_available === false && typeof harvest.fiscal_unavailable_reason === 'string' ? (
                    <p role="status" className="mt-2 text-sm text-gray-300">
                        {t('taxes.harvest.fiscalUnavailable')}: {harvest.fiscal_unavailable_reason}
                    </p>
                ) : null}
            </section>

            <section aria-label={t('taxes.harvest.candidatesTitle')} className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                <h2 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.candidatesTitle')}</h2>
                {repurchaseExclusions.length > 0 ? (
                    <section aria-label={t('taxes.harvest.repurchaseExcludedTitle')} className="mt-3 rounded-lg border border-gray-800 bg-surface-1/60 p-3">
                        <h3 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.repurchaseExcludedTitle')}</h3>
                        <p className="mt-1 text-sm text-gray-300">{t('taxes.harvest.repurchaseExcludedBody')}</p>
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-300">
                            {repurchaseExclusions.map(({ ticker, reason }) => (
                                <li key={ticker} className="break-words">
                                    <span className="font-medium text-gray-100">{ticker}</span>: {repurchaseExclusionReason(reason)}
                                </li>
                            ))}
                        </ul>
                    </section>
                ) : null}
                <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.totalComputable')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(harvest.total_computable_loss_eur))}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.offset')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">{eur(asNumber(harvest.offset_gains_eur))}</dd>
                    </div>
                    <div>
                        <dt className="text-xs text-gray-500">{t('taxes.harvest.savingBand')}</dt>
                        <dd className="text-lg font-semibold text-gray-100">
                            {savingBand
                                ? `${eur(asNumber(savingBand.min_eur))} – ${eur(asNumber(savingBand.max_eur))}`
                                : '—'}
                        </dd>
                    </div>
                </dl>
                {typeof savingBand?.label === 'string' ? (
                    <p className="mt-2 text-sm text-gray-300">{savingBand.label}</p>
                ) : null}
                <p className="mt-1 text-xs text-gray-500">{t('taxes.harvest.savingNote')}</p>
                {/* Glosario y alcance de las cifras junto al escenario. */}
                <div className="mt-3 rounded-lg border border-gray-800 bg-surface-1/60 p-3">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">{t('taxes.harvest.glossaryTitle')}</h3>
                    <dl className="mt-2 space-y-1.5 text-sm leading-6 text-gray-300">
                        <div><dt className="inline font-medium text-gray-100">{t('taxes.harvest.glossaryLatentTerm')}: </dt><dd className="inline">{t('taxes.harvest.glossaryLatentDef')}</dd></div>
                        <div><dt className="inline font-medium text-gray-100">{t('taxes.harvest.glossaryBlockedTerm')}: </dt><dd className="inline">{t('taxes.harvest.glossaryBlockedDef')}</dd></div>
                        <div><dt className="inline font-medium text-gray-100">{t('taxes.harvest.glossaryComputableTerm')}: </dt><dd className="inline">{t('taxes.harvest.glossaryComputableDef')}</dd></div>
                    </dl>
                    <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-gray-300">
                        <li>{t('taxes.harvest.guideTwoMonths')}</li>
                        <li>{t('taxes.harvest.guideOneYear')}</li>
                    </ul>
                    <p className="mt-2 text-sm text-gray-300">{t('taxes.harvest.guideScope')}</p>
                </div>

                {optimizer?.available === true && optimizerSelected.length > 0 ? (
                    <div className="mt-4 rounded-lg border border-teal-900/60 bg-teal-950/10 p-3" data-testid="harvest-optimizer">
                        <h3 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.optimizerTitle')}</h3>
                        <p className="mt-1 text-sm text-gray-300">
                            {optimizerSelected.map((item) => `${item.ticker} (${eur(item.loss)})`).join(' + ')}
                        </p>
                        {asNumber(optimizer.excess_carryforward_eur) !== null && (optimizer.excess_carryforward_eur as number) > 0 ? (
                            <p className="mt-1 text-sm text-gray-300">{t('taxes.harvest.optimizerExcess', { amount: eur(asNumber(optimizer.excess_carryforward_eur)) })}</p>
                        ) : null}
                        {asNumber(optimizer.uncovered_gains_eur) !== null && (optimizer.uncovered_gains_eur as number) > 0 ? (
                            <p className="mt-1 text-sm text-gray-300">{t('taxes.harvest.optimizerUncovered', { amount: eur(asNumber(optimizer.uncovered_gains_eur)) })}</p>
                        ) : null}
                        {optimizerNotNeeded.length > 0 ? (
                            <p className="mt-1 text-sm text-gray-400">{t('taxes.harvest.optimizerNotNeeded', { tickers: optimizerNotNeeded.join(', ') })}</p>
                        ) : null}
                    </div>
                ) : null}

                {candidates.length === 0 ? (
                    <p role="status" className="mt-4 text-sm text-gray-400">{repurchaseExclusions.length > 0 ? t('taxes.harvest.noCandidatesWithExclusions') : t('taxes.harvest.noCandidates')}</p>
                ) : (
                    <>
                    {/* Móvil: tarjeta por candidato con lo decisivo primero
                        (computable y fecha de recompra), sin scroll lateral
                        de 720px que dejaba esas columnas fuera de vista. */}
                    <div className="mt-4 space-y-3 sm:hidden">
                        {candidates.map((candidate) => (
                            <article key={candidate.ticker} className="rounded-lg border border-gray-800 bg-surface-1/60 p-3">
                                <div className="flex items-baseline justify-between gap-3">
                                    <h3 className="font-semibold text-gray-100">{candidate.ticker}</h3>
                                    <p className="text-right">
                                        <span className="block text-xs text-gray-500">{t('taxes.harvest.colComputable')}</span>
                                        <span className="text-lg font-semibold text-gray-100">{eur(candidate.computable_loss_eur)}</span>
                                    </p>
                                </div>
                                <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-2 text-sm text-gray-300">
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colDeadline')}</dt><dd>{f.formatUserDate(candidate.repurchase_deadline, undefined, '—')}</dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colLatentLoss')}</dt><dd>{eur(candidate.latent_loss_eur)}</dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colBlocked')}</dt><dd>{eur(candidate.blocked_loss_eur)}</dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colQuantity')}</dt><dd>{f.formatNumber(candidate.quantity, { maximumFractionDigits: 6 })}</dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colPrice')}</dt><dd>{f.formatPrice(candidate.price_native, candidate.currency)}<span className="block text-xs text-gray-500">{candidate.price_source === 'cotizacion' ? t('taxes.harvest.priceSourceQuote', { date: candidate.price_date }) : t('taxes.harvest.priceSourceSaved', { date: candidate.price_date })}{candidate.price_stale ? ` · ${t('taxes.harvest.priceStale')}` : ''}</span></dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colProceeds')}</dt><dd>{eur(candidate.proceeds_eur)}</dd></div>
                                    <div><dt className="text-xs text-gray-500">{t('taxes.harvest.colCost')}</dt><dd>{eur(candidate.cost_eur)}</dd></div>
                                </dl>
                                {candidate.fully_blocked === true ? <p className="mt-2 text-xs text-gray-500">{t('taxes.harvest.blockedCandidateNote')}</p> : null}
                            </article>
                        ))}
                    </div>
                    <div className="scroll-affordance-x mt-4 hidden overflow-x-auto sm:block" role="region" tabIndex={0} aria-label={t('taxes.harvest.candidatesTitle')}>
                        <table className="w-full min-w-[720px] text-left text-sm">
                            <thead>
                                <tr className="border-b border-gray-700/60 text-xs uppercase tracking-wide text-gray-500">
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colTicker')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colQuantity')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colPrice')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colProceeds')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colCost')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colLatentLoss')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colBlocked')}</th>
                                    <th scope="col" className="py-2 pr-3">{t('taxes.harvest.colComputable')}</th>
                                    <th scope="col" className="py-2">{t('taxes.harvest.colDeadline')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {candidates.map((candidate) => (
                                    <tr key={candidate.ticker} className="border-b border-gray-800 align-top text-gray-200">
                                        <td className="py-2 pr-3 font-medium">{candidate.ticker}</td>
                                        <td className="py-2 pr-3">{f.formatNumber(candidate.quantity, { maximumFractionDigits: 6 })}</td>
                                        <td className="py-2 pr-3">
                                            {f.formatPrice(candidate.price_native, candidate.currency)}
                                            <span className="block text-xs text-gray-500">
                                                {candidate.price_source === 'cotizacion'
                                                    ? t('taxes.harvest.priceSourceQuote', { date: candidate.price_date })
                                                    : t('taxes.harvest.priceSourceSaved', { date: candidate.price_date })}
                                                {candidate.price_stale ? ` · ${t('taxes.harvest.priceStale')}` : ''}
                                            </span>
                                        </td>
                                        <td className="py-2 pr-3">{eur(candidate.proceeds_eur)}</td>
                                        <td className="py-2 pr-3">{eur(candidate.cost_eur)}</td>
                                        <td className="py-2 pr-3">{eur(candidate.latent_loss_eur)}</td>
                                        <td className="py-2 pr-3">{eur(candidate.blocked_loss_eur)}</td>
                                        <td className="py-2 pr-3 font-semibold">{eur(candidate.computable_loss_eur)}</td>
                                        <td className="py-2">
                                            {f.formatUserDate(candidate.repurchase_deadline, undefined, '—')}
                                            {candidate.fully_blocked === true ? <span className="block text-xs text-gray-500">{t('taxes.harvest.blockedCandidateNote')}</span> : null}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    </>
                )}
            </section>

            {sinPerdidaTickers.length > 0 ? (
                <section aria-label={t('taxes.harvest.noLossTitle')} className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                    <h2 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.noLossTitle')}</h2>
                    <p className="mt-1 text-sm text-gray-400">
                        {t('taxes.harvest.noLossBody', { tickers: sinPerdidaTickers.join(', ') })}
                    </p>
                </section>
            ) : null}

            {sinDatos.length > 0 ? (
                <section aria-label={t('taxes.harvest.sinDatosTitle')} className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                    <h2 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.sinDatosTitle')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-400">
                        {sinDatos.map((item) => (
                            <li key={item.ticker}>
                                <span className="font-medium text-gray-200">{item.ticker}</span>: {item.reason}
                            </li>
                        ))}
                    </ul>
                </section>
            ) : null}

            <section aria-label={t('taxes.harvest.methodTitle')} className="rounded-xl border border-gray-700/60 bg-surface-2/40 p-4">
                <h2 className="text-sm font-semibold text-gray-100">{t('taxes.harvest.methodTitle')}</h2>
                <p className="mt-1 text-sm text-gray-400">{asString(harvest.method)}</p>
                {(() => {
                    const sources = asRecord(harvest.sources);
                    if (!sources) return null;
                    const labels: Record<string, string> = {
                        lirpf_art_33_5_f: 'Art. 33.5.f LIRPF',
                        lirpf_art_37_2: 'Art. 37.2 LIRPF',
                        lirpf_art_49_1: 'Art. 49.1 LIRPF',
                        orden_hac_277_2026: 'Orden HAC/277/2026 (Renta 2025)',
                    };
                    return (
                        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
                            {Object.entries(sources).map(([key, url]) => (
                                <li key={key}>
                                    <a href={String(url)} target="_blank" rel="noreferrer" className="text-teal-300 underline underline-offset-2">
                                        {labels[key] ?? key}
                                    </a>
                                </li>
                            ))}
                        </ul>
                    );
                })()}
            </section>
        </div>
    );
}

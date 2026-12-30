import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { looksLikeTicker } from '@/lib/research/ticker-shape';
import { useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { InfoTip } from '@/components/ui/info-tip';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { isNextRedirectError } from '@/lib/types/errors';
import { PaperProposalCard } from './PaperProposalCard';
import { AiAvailabilityNotice, useAiAvailability, type AiAvailabilityHandle } from '@/components/ai/AiAvailabilityNotice';
import { PaperCalibrationView } from './PaperCalibrationView';
import { closePaperProposal, feedPaperProposalsNow, getCompanyPaperTrades, getPaperTrading, type PaperState } from '@/lib/actions/paper-trading.actions';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';

const numberFor = (t: TranslateFn, locale: Locale) => (value: string | number | null) => value === null ? t('propicks.paper.noData') : Number(value).toLocaleString(locale === 'en' ? 'en-US' : 'es-ES', { maximumFractionDigits: 2 });

/** Presupuesto de la carga de la cartera simulada: dos lecturas en
    paralelo, cada una acotada a ~24 s (15 s + reintento de 8 s). */
const PAPER_LOAD_TIMEOUT_MS = 35_000;
const horizon = (value: string, t: TranslateFn) => t(value === 'five_years' ? 'propicks.paper.horizonFive' : 'propicks.paper.horizonShort');


function PaperFeedButton({ t }: { t: TranslateFn }) {
    const [state, setState] = useState<'idle' | 'feeding' | 'queued' | 'error'>('idle');
    const handleFeed = async () => {
        setState('feeding');
        let success = false;
        try {
            const result = await feedPaperProposalsNow();
            success = result.success;
        } catch {
            success = false;
        } finally {
            // Un rechazo no puede dejar el botón en «Encolando…» para siempre.
            setState(success ? 'queued' : 'error');
        }
    };
    const loading = state === 'feeding';
    return (
        <div className="flex flex-col items-center gap-2">
            <Button
                onClick={handleFeed}
                disabled={loading || state === 'queued'}
                aria-busy={loading}
            >
                {loading ? t('propicks.paper.feeding') : t('propicks.paper.generate')}
            </Button>
            {state === 'queued' ? (
                <p className="text-sm text-teal-300">{t('propicks.paper.queued')}</p>
            ) : null}
            {state === 'error' ? (
                <p className="text-sm text-red-400">{t('propicks.paper.feedError')}</p>
            ) : null}
        </div>
    );
}

export function PaperTradingContent({ data, locale = DEFAULT_LOCALE, onClose, closingId = null, closeError = null, scoreStale = false, availability }: {
    data: PaperState; locale?: Locale;
    onClose?: (proposalId: number) => void; closingId?: number | null; closeError?: string | null; scoreStale?: boolean;
    availability?: AiAvailabilityHandle;
}) {
    const t = createTranslator(locale);
    const number = numberFor(t, locale);
    // El error de la acción es una frase fija en castellano: se pinta la del idioma elegido.
    if (data.error) return <p role="alert" className="text-red-300">{t('propicks.paper.loadError')}</p>;
    return <section className="min-w-0 space-y-4" aria-label={t('propicks.paper.sectionLabel')}>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
            <h2 className="flex min-w-0 items-center gap-1 text-xl font-semibold text-gray-100">
                {t('propicks.paper.heading')}
                <InfoTip label={t('propicks.paper.heading')}><p>{t('propicks.paper.intro')}</p></InfoTip>
            </h2>
            <Link href="/paper-trading" prefetch={false}
                className="inline-flex min-h-11 items-center rounded-sm text-sm text-teal-300 underline underline-offset-4 hover:text-teal-200 focus-visible:outline-2 focus-visible:outline-teal-300">
                {t('propicks.paper.demoLink')}
            </Link>
        </div>
        {availability ? <AiAvailabilityNotice availability={availability} /> : null}
        {closeError ? (
            <p role="alert" className="text-sm text-red-300">{closeError}</p>
        ) : null}
        {scoreStale ? <p role="status" className="text-sm text-gray-400">{t('propicks.paper.closeScoreStale')}</p> : null}
        <div className="grid gap-3 sm:grid-cols-2">
            {data.score.groups.map(group => <article key={`${group.horizon}-${group.currency}`} className="rounded-lg border border-gray-700 bg-gray-800/50 p-4">
                <h3 className="font-medium text-teal-300">{horizon(group.horizon, t)} · {group.currency === 'sin_datos' ? t('propicks.paper.noCurrency') : group.currency}</h3>
                <dl className="mt-3 grid grid-cols-2 gap-2 text-sm text-gray-300">
                    <dt>{t('propicks.paper.winsClosed')}</dt><dd>{group.wins} / {group.closed}</dd>
                    {/* Con n=2 no se puede publicar un «50 % de acierto» sin
                        decir sobre cuantas: el n va junto a cada porcentaje
                        (vivo A12: 1/2 aciertos, 50 %, neto -158,34 USD). */}
                    <dt>{t('propicks.paper.hitRate')}</dt><dd>{group.hit_rate === null ? t('propicks.paper.noData') : `${number(group.hit_rate * 100)}${locale === 'en' ? '%' : ' %'} (n=${group.closed})`}</dd>
                    <dt>{t('propicks.paper.lossesFlat')}</dt><dd>{group.losses} / {group.flat}</dd>
                    <dt>{t('propicks.paper.grossClosed')}</dt><dd>{number(group.realized_pnl)}</dd>
                    <dt>{t('propicks.paper.grossOpen')}</dt><dd>{number(group.unrealized_pnl)}</dd>
                    <dt>{t('propicks.paper.openNoPrice')}</dt><dd>{group.missing_marks}</dd>
                    <dt>{t('propicks.paper.netClosed')}</dt><dd>{group.realized_pnl_net === null || group.realized_pnl_net === undefined ? t('propicks.paper.noData') : number(group.realized_pnl_net)}</dd>
                    <dt>{t('propicks.paper.closedWithNet')}</dt><dd>{t('propicks.paper.closedNetOf', { net: group.closed_net ?? 0, closed: group.closed })}</dd>
                    <dt>{t('propicks.paper.excludedCorporate')}</dt><dd>{group.closed_distorted ?? 0}</dd>
                </dl>
            </article>)}
        </div>
        <PaperCalibrationView data={data.score.calibracion} locale={locale} />
        {data.trades.length === 0 && (
            <div className="flex flex-col items-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-6 text-center">
                <p className="text-gray-400">{t('propicks.paper.empty')}</p>
                <PaperFeedButton t={t} />
            </div>
        )}
        {data.trades.map(trade => <PaperProposalCard key={trade.id} trade={trade} locale={locale} onClose={onClose} closing={closingId === trade.id} closeDisabled={closingId !== null} availability={availability} />)}
        <details className="text-xs text-gray-400"><summary className="min-h-11 cursor-pointer py-2 sm:min-h-10">{t('propicks.paper.basisTitle')}</summary><p className="mt-2">{t('propicks.paper.basisText')}</p></details>
    </section>;
}

export default function PaperTradingView({ locale = DEFAULT_LOCALE }: { locale?: Locale }) {
    const values = useSearchParams()?.getAll('ticker') ?? [];
    if (!values.length) return <PaperBook locale={locale} />;

    const t = createTranslator(locale);
    const ticker = values[0].trim().toUpperCase();
    const all = <Link prefetch={false} href="/propicks?tab=paper" className="inline-flex min-h-11 items-center text-sm text-teal-300 underline">
        {t('propicks.paper.allResults')}
    </Link>;
    // No convertir una referencia inválida en resultados de otras empresas.
    if (values.length !== 1 || ticker.includes('%') || !looksLikeTicker(ticker)) {
        return <div><p role="alert">{t('propicks.paper.invalidTicker')}</p>{all}</div>;
    }
    return <section className="min-w-0 space-y-3">
        <h2 className="text-xl font-semibold text-gray-100">{t('propicks.paper.companyTitle', { ticker })}</h2>
        <div className="flex flex-wrap gap-x-5">
            {/* La ficha puede estar cacheada con este mismo hash. En la navegación
                cliente se duplicaba (#paper-trading#paper-trading) y se perdía el foco. */}
            <a href={`/research/${encodeURIComponent(ticker)}?view=fuentes#paper-trading`} className="inline-flex min-h-11 items-center text-sm text-teal-300 underline">
                {t('propicks.paper.backToCompany', { ticker })}
            </a>
            {all}
        </div>
        <PaperBook key={ticker} ticker={ticker} locale={locale} />
    </section>;
}

function PaperBook({ locale, ticker }: { locale: Locale; ticker?: string }) {
    const t = createTranslator(locale);
    // Un solo sondeo de disponibilidad para toda la lista: cada tarjeta usa este handle.
    const debateAvailability = useAiAvailability('debate');
    const [data, setData] = useState<PaperState | null>(null);
    const [closingId, setClosingId] = useState<number | null>(null);
    const [closeError, setCloseError] = useState<string | null>(null);
    // Sin presupuesto propio, «Cargando cartera simulada…» quedaba para
    // siempre si la acción se atascaba (en vivo, 2026-12-11: más de 30 s
    // sin resolver ni error). 35 s cubre el camino feliz y acota el atasco.
    const [loadTimedOut, setLoadTimedOut] = useState(false);
    const [reloadCycle, setReloadCycle] = useState(0);
    const reload = () => { setData(null); setLoadTimedOut(false); setReloadCycle((c) => c + 1); };
    useEffect(() => {
        let alive = true;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const timeout = new Promise<null>((resolve) => {
            timer = setTimeout(() => resolve(null), PAPER_LOAD_TIMEOUT_MS);
        });
        // La lista general solo contiene las 100 más recientes. Leer por empresa
        // y volver a filtrar si responde una versión anterior del servicio.
        const request = ticker
            ? getCompanyPaperTrades(ticker).then(({ trades, error }) => ({
                trades: trades.filter((trade) => trade.ticker.toUpperCase() === ticker),
                error,
                score: { groups: [] },
            }))
            : getPaperTrading();
        Promise.race([request, timeout])
            .then((result) => {
                if (!alive) return;
                if (result === null) {
                    setLoadTimedOut(true);
                    setData({ trades: [], score: { groups: [] }, error: createTranslator(locale)('propicks.paper.loadError') });
                } else {
                    setData(result);
                }
            })
            .catch(() => { if (alive) setData({ trades: [], score: { groups: [] }, error: createTranslator(locale)('propicks.paper.loadError') }); })
            .finally(() => clearTimeout(timer));
        return () => { alive = false; clearTimeout(timer); };
    }, [ticker, locale, reloadCycle]);
    const closeLock = useRef(false);
    const [confirmId, setConfirmId] = useState<number | null>(null);
    const [scoreStale, setScoreStale] = useState(false);
    const selected = data?.trades.find((trade) => trade.id === confirmId && trade.status === 'open');
    const handleClose = async (proposalId: number) => {
        if (closeLock.current) return;
        closeLock.current = true;
        setClosingId(proposalId);
        setCloseError(null);
        try {
            const result = await closePaperProposal(proposalId);
            if (!result.success) {
                setCloseError(t(result.reason === 'price_unavailable' ? 'propicks.paper.closePriceUnavailable'
                    : result.reason === 'quote_not_after_entry' ? 'propicks.paper.closeQuoteAfterEntry'
                    : 'propicks.paper.closeError'));
                return;
            }
            setData((prev) => prev ? { ...prev, trades: prev.trades.map((trade) => trade.id === proposalId ? {
                ...result.trade,
                // POST sends the model row, not the GET-only thesis expansion.
                thesis_anchor: result.trade.thesis_anchor === undefined && result.trade.thesis_version_id === trade.thesis_version_id
                    ? trade.thesis_anchor
                    : result.trade.thesis_anchor,
            } : trade) } : prev);
            setScoreStale(true);
            try {
                const refreshed = await getPaperTrading();
                if (!refreshed.error && refreshed.trades.some((trade) => trade.id === proposalId && trade.status === 'closed')) {
                    setData(refreshed);
                    setScoreStale(false);
                }
            } catch (error) {
                if (isNextRedirectError(error)) throw error;
                // The confirmed close is still shown; do not claim a fresh score.
            }
        } catch (error) {
            if (isNextRedirectError(error)) throw error;
            setCloseError(t('propicks.paper.closeError'));
        } finally {
            closeLock.current = false;
            setClosingId(null);
        }
    };
    if (!data) return <p role="status" className="text-gray-400">{t('propicks.paper.loading')}</p>;
    if (data.error) {
        // Error declarado con reintento real (nueva petición). Antes la
        // rama de error solo pintaba el texto, sin forma de reintentar
        // sin salir de la pestaña.
        return (
            <div className="space-y-3">
                <p role="alert" className="text-red-300">{t(loadTimedOut ? 'propicks.paper.timeout' : 'propicks.paper.loadError')}</p>
                <Button onClick={reload} variant="outline" className="min-h-11 gap-2">
                    <RefreshCw aria-hidden="true" className="h-4 w-4" />
                    {t('common.actions.retry')}
                </Button>
            </div>
        );
    }
    if (ticker) {
        // Detalle de solo lectura: sin calibración del libro global ni acciones
        // para generar propuestas o cerrar operaciones desde la ficha.
        return data.trades.length
            ? <><AiAvailabilityNotice availability={debateAvailability} />{data.trades.map((trade) => <PaperProposalCard key={trade.id} trade={trade} locale={locale} availability={debateAvailability} />)}</>
            : <p role="status" className="text-sm text-gray-400">{t('propicks.paper.companyEmpty', { ticker })}</p>;
    }
    return <>
        <PaperTradingContent data={data} locale={locale} onClose={(id) => { if (!closeLock.current) setConfirmId(id); }} closingId={closingId} closeError={closeError} scoreStale={scoreStale} availability={debateAvailability} />
        {selected ? <ConfirmDialog open onOpenChange={(open) => { if (!open) setConfirmId(null); }}
            title={t('propicks.paper.closeConfirmTitle', { ticker: selected.ticker })}
            description={t('propicks.paper.closeConfirmBody')}
            confirmLabel={t('propicks.paper.closeAction')} cancelLabel={t('common.actions.cancel')}
            onConfirm={() => { void handleClose(selected.id); }} /> : null}
    </>;
}

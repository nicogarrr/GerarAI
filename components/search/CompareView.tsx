"use client"

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Loader2, Scale, Search, Star, X } from "lucide-react";
import { useFormat, useLocale, useT } from "@/lib/i18n/client";
import { changeToneClass } from "@/lib/format";
import { fetchExtendedQuotes } from "@/lib/market/extended-quotes-fetch";
import { quoteChangeBasis, quoteObservationLabel, type ExtendedQuote } from "@/lib/market/extended-quote";
import { boundedSafetyMargin, safetyMargin, type ValuationSummary } from "@/lib/research/valuation-summary";
import { extremeRatioSide, fairValueReading } from "@/lib/watchlist/list-overview";
import { loadRecentStocks } from "@/lib/search/recent-stocks";
import { requestOpenSearchCommand } from "@/lib/search/search-command-store";
import SavedViewsBar from "@/components/share/SavedViewsBar";
import { bestCompareIndices, compareHref } from "@/lib/saved-views";
import {
    clearCompareStocks,
    loadCompareStocks,
    loadFavoriteStocks,
    removeCompareStock,
    saveCompareStocks,
    subscribeSavedStocks,
    toggleFavoriteStock,
    COMPARE_STOCKS_MAX,
    type SavedStock,
} from "@/lib/search/saved-stocks";

type Piotroski = ValuationSummary['health']['piotroski'];

function isPartialPiotroski(p: Piotroski): boolean {
    return p.score == null || p.partial === true || p.evaluated !== 9;
}

type SourceResult<T> = { key: string; status: 'ready'; data: T } | { key: string; status: 'failed' };

async function loadValuations(symbols: string[]): Promise<Record<string, ValuationSummary>> {
    const response = await fetch(`/api/valuation-summaries?symbols=${encodeURIComponent(symbols.join(','))}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(30_000),
    });
    if (!response.ok) throw new Error('valuation');
    const body = await response.json() as { data?: Record<string, ValuationSummary> | null; error?: string | null };
    if (body.error || !body.data) throw new Error('valuation');
    return body.data;
}

function useCompareSource<T>(symbolsKey: string, load: (symbols: string[]) => Promise<T>) {
    const [result, setResult] = useState<SourceResult<T> | null>(null);
    const [attempt, setAttempt] = useState(0);
    const key = `${attempt}:${symbolsKey}`;
    // Descarta el último resultado al salir de su selección. Si se vuelve a
    // ella antes de que termine otra consulta, no debe reaparecer como vigente.
    if (result && result.key !== key) setResult(null);
    useEffect(() => {
        if (!symbolsKey) return;
        let active = true;
        void load(symbolsKey.split(',')).then(
            (data) => { if (active) setResult({ key, status: 'ready', data }); },
            () => { if (active) setResult({ key, status: 'failed' }); },
        );
        return () => { active = false; };
    }, [key, load, symbolsKey]);
    const current = result?.key === key ? result : null;
    return {
        data: current?.status === 'ready' ? current.data : null,
        failed: current?.status === 'failed',
        pending: !current,
        retry: () => setAttempt((value) => value + 1),
    };
}

/**
 * Comparador persistente: la selección vive en la bandeja
 * (localStorage, saved-stocks) y el deep-link ?symbols= la siembra, así
 * que compartir/recargar conserva la comparación y la bandeja del shell
 * y esta tabla nunca cuentan historias distintas. Las cifras salen de
 * las mismas lecturas en lote que cartera/watchlist (extended-quotes +
 * valuation-summaries): ninguna métrica nueva ni inventada; lo que no
 * hay se dice «Sin dato».
 */
export default function CompareView({ initialSymbols }: { initialSymbols: string[] }) {
    const t = useT();
    const locale = useLocale();
    const { formatPercent, formatPrice, formatMarketDate, formatNumber } = useFormat();
    const [stocks, setStocks] = useState<SavedStock[]>([]);
    const [favorites, setFavorites] = useState<SavedStock[]>([]);
    const [seeded, setSeeded] = useState(false);

    // Siembra inicial: ?symbols= manda (deep-link) y se guarda en la
    // bandeja; sin parámetro, manda la bandeja guardada. Los nombres se
    // rescatan de favoritos/recientes/bandeja si ya se conocían.
    useEffect(() => {
        const known = new Map<string, SavedStock>();
        for (const row of [...loadCompareStocks(), ...loadFavoriteStocks(), ...loadRecentStocks()]) {
            if (!known.has(row.symbol)) known.set(row.symbol, row);
        }
        if (initialSymbols.length > 0) {
            const seeded = initialSymbols.slice(0, COMPARE_STOCKS_MAX).map((symbol) =>
                known.get(symbol) ?? { symbol, name: symbol, exchange: "", type: "Common Stock" });
            setStocks(saveCompareStocks(seeded));
        } else {
            setStocks(loadCompareStocks());
        }
        setFavorites(loadFavoriteStocks());
        setSeeded(true);
        return subscribeSavedStocks(() => {
            setStocks(loadCompareStocks());
            setFavorites(loadFavoriteStocks());
        });
        // initialSymbols llega del servidor y no cambia en esta vista.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const symbolsKey = stocks.map((stock) => stock.symbol).join(",");

    // La URL sigue a la selección: quitar/añadir empresas actualiza
    // ?symbols= sin navegar, así copiar el enlace comparte lo que se ve
    // y no la selección con la que se entró. replaceState, no push: cada
    // toque en la bandeja no debe ensuciar el historial.
    useEffect(() => {
        if (!seeded) return;
        const href = compareHref(symbolsKey ? symbolsKey.split(",") : []);
        if (`${window.location.pathname}${window.location.search}` !== href) {
            window.history.replaceState(null, "", href);
        }
    }, [seeded, symbolsKey]);

    // Precios y valoraciones llegan por separado: una fuente lenta no
    // oculta la otra y se reintenta únicamente la que haya fallado.
    const quotes = useCompareSource<Record<string, ExtendedQuote | null>>(symbolsKey, fetchExtendedQuotes);
    const summaries = useCompareSource(symbolsKey, loadValuations);
    const failed = quotes.failed || summaries.failed;
    const pending = quotes.pending || summaries.pending;
    const retryFailed = () => {
        if (quotes.failed) quotes.retry();
        if (summaries.failed) summaries.retry();
    };

    const favoriteSymbols = useMemo(
        () => new Set(favorites.map((row) => row.symbol)),
        [favorites],
    );
    const noData = t("ui.compare.noData");

    const cell = (stock: SavedStock, row: string): React.ReactNode => {
        const quoteRow = row === 'price' || row === 'change' || row === 'previousClose';
        const waiting = quoteRow ? quotes.pending : row === 'margin' ? pending && !failed : summaries.pending;
        if (waiting) return '…';
        const quote = quotes.data?.[stock.symbol] ?? null;
        const summary = summaries.data?.[stock.symbol] ?? null;
        const fair = summary?.fair_value ?? null;
        switch (row) {
            case "price": {
                if (quote?.price == null) return noData;
                // Sesión de cada precio: el comparador mezcla mercados y un
                // post-cierre de ayer junto a un precio en vivo de hoy se
                // leían como la misma foto. Misma etiqueta que la ficha.
                const session = quoteObservationLabel(quote, locale === 'en' ? 'en' : 'es')
                    ?? (quote.trading_date
                        ? t("researchShared.sessionDate", { date: formatMarketDate(quote.trading_date) })
                        : t("research.dateMissing"));
                return (
                    <>
                        {formatPrice(quote.price, quote.currency ?? undefined)}
                        <span className="block text-xs font-normal text-gray-500">{session}</span>
                    </>
                );
            }
            case "change": {
                const pct = quote?.change_percent ?? quote?.close_change_percent ?? null;
                if (pct == null || !quote) return noData;
                // Base de la variación con su sesión: un % contra el cierre
                // del viernes no es el % de hoy.
                const basis = quote.change_percent != null
                    ? quoteChangeBasis(quote)
                    : null;
                const basisLabel = basis
                    ? t("markets.live.changeBase", { date: formatMarketDate(basis.day) })
                    : quote.close_change_date && quote.close_change_previous_date
                        ? t("researchShared.sessionDateVs", { date: formatMarketDate(quote.close_change_date), previous: formatMarketDate(quote.close_change_previous_date) })
                        : null;
                return (
                    <>
                        <span className={changeToneClass(pct)}>
                            {formatPercent(pct / 100, { digits: 2, signDisplay: "always" })}
                        </span>
                        {basisLabel ? <span className="block text-xs font-normal text-gray-500">{basisLabel}</span> : null}
                    </>
                );
            }
            case "previousClose":
                return quote?.previous_close != null ? (
                    <>
                        {formatPrice(quote.previous_close, quote.currency ?? undefined)}
                        <span className="block text-xs font-normal text-gray-500">
                            {quote.previous_close_date
                                ? t("researchShared.sessionDate", { date: formatMarketDate(quote.previous_close_date) })
                                : t("research.dateMissing")}
                        </span>
                    </>
                ) : noData;
            case "fairValue": {
                if (!fair) return noData;
                // Cuarentena general: extremo no publicable sin cifra, con motivo.
                const reading = fairValueReading({
                    fair_value: fair.value, fair_value_publishable: fair.publishable,
                    fair_value_source: null, fair_value_label: fair.label,
                    valuation_side: null, currency: fair.currency,
                    fair_value_as_of: fair.as_of, fair_value_reason: fair.reason,
                    fair_value_stale: fair.stale,
                }, quote?.price ?? null, quote?.currency ?? null, locale);
                if (reading.quarantined) return <span className="block text-xs text-warn">{reading.reason}</span>;
                if (reading.value === null) return reading.reason ?? noData;
                // La valoración llega por separado. Sin precio comparable todavía
                // no sabemos si la cifra orientativa está en cuarentena.
                if (!fair.publishable && reading.ratio === null) {
                    if (quotes.pending) return '…';
                    return <span className="block text-xs text-warn">{t("researchShared.valuationSummary.fairValueReasons.needsPrice")}</span>;
                }
                const side = extremeRatioSide(reading.ratio);
                if (side) {
                    const cap = side === 'above' ? `>${formatNumber(5)}×` : `<${formatNumber(0.2)}×`;
                    return (
                        <>
                            <span title={formatPrice(reading.value, fair.currency ?? undefined)}>{cap}</span>
                            <span className="block text-xs text-warn">{t("watchlist.page.fairValue.extreme")}</span>
                            {fair.stale ? <span className="block text-xs text-warn">{t("ui.compare.stale")}</span> : null}
                        </>
                    );
                }
                return (
                    <>
                        {formatPrice(reading.value, fair.currency ?? undefined)}
                        {!fair.publishable ? (
                            <span className="block text-xs text-warn">{t("ui.compare.notPublishable")}</span>
                        ) : fair.stale ? (
                            <span className="block text-xs text-warn">{t("ui.compare.stale")}</span>
                        ) : fair.as_of ? (
                            <span className="block text-xs text-gray-500">
                                {t("ui.compare.asOf", { date: formatMarketDate(fair.as_of) })}
                            </span>
                        ) : null}
                    </>
                );
            }
            case "margin": {
                const margin = fair ? safetyMargin(quote?.price ?? null, quote?.currency ?? null, fair) : null;
                return margin == null ? noData : (
                    <span className={margin > 0 ? "text-good" : margin < 0 ? "text-bad" : "text-gray-100"}>
                        {boundedSafetyMargin(margin).capped ? "≤ " : ""}
                        {formatPercent(boundedSafetyMargin(margin).value, { signDisplay: "always" })}
                    </span>
                );
            }
            case "health": {
                const p = summary?.health?.piotroski;
                if (!p) return noData;
                // Mismo formato X/9 que la ficha: sin nota no se pinta el recuento
                // de evaluados como si fuera la nota, y con nota parcial se
                // declara cuántos criterios se evaluaron.
                if (p.score == null) return t("researchShared.valuationSummary.piotroskiPartial", { count: p.evaluated });
                return isPartialPiotroski(p)
                    ? t("researchShared.valuationSummary.piotroskiPartialScore", { score: p.score, count: p.evaluated })
                    : `${p.score}/9`;
            }
            case "reverseDcf": {
                const r = summary?.reverse_dcf;
                return r?.status === "ok" && r.required_revenue_growth != null
                    ? formatPercent(r.required_revenue_growth)
                    : noData;
            }
            default:
                return noData;
        }
    };

    // Valor numérico comparable por fila para destacar la mejor celda.
    // Precio/valor justo no compiten: divisas y escalas distintas por
    // empresa harían «mejor» a un número sin significado.
    const numericCell = (stock: SavedStock, row: string): number | null => {
        const quote = quotes.data?.[stock.symbol] ?? null;
        const summary = summaries.data?.[stock.symbol] ?? null;
        switch (row) {
            case "change":
                return quote?.change_percent ?? quote?.close_change_percent ?? null;
            case "margin": {
                const fair = summary?.fair_value ?? null;
                return fair ? safetyMargin(quote?.price ?? null, quote?.currency ?? null, fair) : null;
            }
            case "health": {
                const p = summary?.health?.piotroski;
                // Los puntos sin evaluar no son puntos perdidos. Una nota
                // parcial se puede leer, pero no compite con notas de 9/9.
                return p && !isPartialPiotroski(p) ? p.score : null;
            }
            case "reverseDcf": {
                const r = summary?.reverse_dcf;
                return r?.status === "ok" ? r.required_revenue_growth : null;
            }
            default:
                return null;
        }
    };
    // Con una nota parcial visible, «Mejor» junto a una nota completa
    // inferior seguiría pareciendo una contradicción. No se etiqueta la fila.
    const hasVisiblePartialHealth = stocks.some(({ symbol }) => {
        const p = summaries.data?.[symbol]?.health?.piotroski;
        return p != null && isPartialPiotroski(p);
    });
    const bestDirection: Record<string, "higher" | "lower"> = {
        change: "higher",
        margin: "higher",
        ...(hasVisiblePartialHealth ? {} : { health: "higher" as const }),
        reverseDcf: "lower",
    };

    const rows = [
        ["price", "ui.compare.price"],
        ["change", "ui.compare.change"],
        ["previousClose", "ui.compare.previousClose"],
        ["fairValue", "ui.compare.fairValue"],
        ["margin", "ui.compare.margin"],
        ["health", "ui.compare.health"],
        ["reverseDcf", "ui.compare.reverseDcf"],
    ] as const;

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-6xl">
            <header className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1">
                    <h1 className="flex items-center gap-2 text-2xl font-bold text-gray-100">
                        <Scale aria-hidden="true" className="h-6 w-6 text-teal-300" />
                        {t("ui.compare.title")}
                    </h1>
                    <p className="mt-1 max-w-3xl text-sm leading-relaxed text-gray-400">
                        {t("ui.compare.subtitle")}
                    </p>
                </div>
                {stocks.length > 0 ? (
                    <button
                        type="button"
                        onClick={() => setStocks(clearCompareStocks())}
                        className="inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm text-gray-300 transition-colors hover:border-gray-500 hover:text-gray-100"
                    >
                        {t("ui.compare.clear")}
                    </button>
                ) : null}
            </header>

            {/* Antes de hidratar aún no sabemos si hay símbolos guardados. */}
            {seeded ? (
                <div className="mt-4">
                    <SavedViewsBar scope="comparador" currentHref={compareHref(stocks.map((stock) => stock.symbol))} />
                </div>
            ) : null}

            {!seeded ? (
                <p role="status" aria-busy="true" className="mt-6 flex items-center gap-2 text-sm text-gray-400">
                    <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-teal-400" />
                    {t("common.states.loading")}
                </p>
            ) : stocks.length === 0 ? (
                <section className="mt-6 rounded-2xl border border-gray-800 bg-surface-1 p-5">
                    <p className="text-sm leading-relaxed text-gray-300">{t("ui.compare.empty")}</p>
                    <button
                        type="button"
                        onClick={() => requestOpenSearchCommand()}
                        className="mt-4 inline-flex min-h-11 items-center gap-2 rounded-lg bg-teal-500 px-4 text-sm font-semibold text-gray-950 transition-colors hover:bg-teal-400"
                    >
                        <Search aria-hidden="true" className="h-4 w-4" />
                        {t("ui.compare.openSearch")}
                    </button>
                    {favorites.length > 0 ? (
                        <p className="mt-4 flex flex-wrap items-center gap-1.5 text-sm text-gray-400">
                            <Star aria-hidden="true" className="h-4 w-4 text-gray-400" />
                            {favorites.map((fav) => (
                                <Link
                                    key={fav.symbol}
                                    href={`/research/${encodeURIComponent(fav.symbol)}`}
                                    className="inline-flex min-h-11 items-center rounded-full border border-gray-700 px-3 font-mono text-gray-100 hover:border-teal-500"
                                >
                                    {fav.symbol}
                                </Link>
                            ))}
                        </p>
                    ) : null}
                </section>
            ) : (
                <>
                    {stocks.length < 2 ? (
                        <p role="status" className="mt-4 text-sm text-gray-400">{t("ui.compare.needTwo")}</p>
                    ) : null}
                    {pending ? (
                        <p role="status" aria-busy="true" className="mt-6 flex items-center gap-2 text-sm text-gray-400">
                            <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-teal-400" />
                            {t("ui.compare.loading")}
                        </p>
                    ) : null}
                    {failed ? (
                        <div className="mt-6 flex flex-wrap items-center gap-3">
                            <p role="alert" className="text-sm text-gray-300">
                                {quotes.failed && summaries.failed
                                    ? t("ui.compare.failed")
                                    : t("ui.system.unavailable", {
                                        feature: t(quotes.failed ? "ui.compare.price" : "ui.compare.fairValue"),
                                    })}
                            </p>
                            <button
                                type="button"
                                onClick={retryFailed}
                                className="inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-4 text-sm font-medium text-teal-300 hover:border-teal-700"
                            >
                                {t("ui.compare.retry")}
                            </button>
                        </div>
                    ) : null}
                    <div className="mt-4 overflow-x-auto rounded-2xl border border-gray-800 bg-surface-1">
                        <table className="w-full min-w-[36rem] border-collapse text-left text-sm">
                            <thead>
                                <tr className="border-b border-gray-800">
                                    <th scope="col" className="px-4 py-3 font-medium text-gray-500">
                                        <span className="sr-only">{t("ui.compare.title")}</span>
                                    </th>
                                    {stocks.map((stock) => {
                                        const isFavorite = favoriteSymbols.has(stock.symbol);
                                        return (
                                            <th key={stock.symbol} scope="col" className="min-w-36 px-4 py-3 align-top">
                                                <div className="flex items-start gap-1">
                                                    <div className="min-w-0 flex-1">
                                                        <Link
                                                            href={`/research/${encodeURIComponent(stock.symbol)}`}
                                                            aria-label={t("ui.compare.openPage", { symbol: stock.symbol })}
                                                            className="font-mono text-base font-bold text-gray-100 underline decoration-gray-700 underline-offset-4 hover:decoration-teal-400"
                                                        >
                                                            {stock.symbol}
                                                        </Link>
                                                        {stock.name !== stock.symbol ? (
                                                            <div className="mt-0.5 line-clamp-2 text-xs font-normal text-gray-400">{stock.name}</div>
                                                        ) : null}
                                                        {stock.exchange ? (
                                                            <div className="text-xs font-normal text-gray-500">{stock.exchange}</div>
                                                        ) : null}
                                                    </div>
                                                    <button
                                                        type="button"
                                                        aria-pressed={isFavorite}
                                                        aria-label={t(isFavorite ? "ui.compare.removeFavorite" : "ui.compare.addFavorite", { symbol: stock.symbol })}
                                                        onClick={() => setFavorites(toggleFavoriteStock(stock))}
                                                        className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-gray-400 transition-colors hover:bg-surface-2 hover:text-gray-400"
                                                    >
                                                        <Star aria-hidden="true" className={`h-4 w-4 ${isFavorite ? "fill-gray-400 text-gray-400" : ""}`} />
                                                    </button>
                                                    <button
                                                        type="button"
                                                        aria-label={t("ui.compare.remove", { symbol: stock.symbol })}
                                                        onClick={() => setStocks(removeCompareStock(stock.symbol))}
                                                        className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-gray-400 transition-colors hover:bg-surface-2 hover:text-gray-100"
                                                    >
                                                        <X aria-hidden="true" className="h-4 w-4" />
                                                    </button>
                                                </div>
                                            </th>
                                        );
                                    })}
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map(([row, labelKey]) => {
                                    const direction = bestDirection[row];
                                    const best = direction
                                        ? bestCompareIndices(stocks.map((stock) => numericCell(stock, row)), direction)
                                        : [];
                                    return (
                                    <tr key={row} className="border-b border-gray-800/60 last:border-0">
                                        <th scope="row" className="px-4 py-3 font-medium text-gray-400">
                                            {t(labelKey)}
                                        </th>
                                        {stocks.map((stock, stockIndex) => (
                                            <td key={stock.symbol} className={`px-4 py-3 tabular-nums text-gray-100 ${best.includes(stockIndex) ? "bg-teal-500/10 font-semibold" : ""}`}>
                                                {cell(stock, row)}
                                                {best.includes(stockIndex) ? (
                                                    <span className="ml-2 rounded-full border border-teal-700 px-2 py-0.5 text-xs font-medium text-teal-300">
                                                        {t("ui.compare.best")}
                                                    </span>
                                                ) : null}
                                            </td>
                                        ))}
                                    </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                </>
            )}
        </main>
    );
}

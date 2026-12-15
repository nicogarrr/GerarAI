import type { Metadata } from "next";
import CompareView from "@/components/search/CompareView";
import { SYMBOL_VALIDATION } from "@/lib/constants";
import { i18nPageMetadata } from "@/lib/i18n/metadata";
import { COMPARE_STOCKS_MAX } from "@/lib/search/saved-stocks";

export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata("ui.compare.title", "ui.compare.subtitle");
}

/**
 * Comparador persistente: ?symbols=AAPL,MSFT siembra la bandeja guardada
 * en el navegador (deep-link compartible/recargable); sin parámetro se
 * abre con lo que la bandeja ya traía del buscador global.
 */
export default async function ComparadorPage({
    searchParams,
}: {
    searchParams: Promise<{ symbols?: string | string[] }>;
}) {
    const params = await searchParams;
    const raw = Array.isArray(params.symbols) ? params.symbols.join(",") : params.symbols ?? "";
    const initialSymbols = [...new Set(
        raw.split(",")
            .map((symbol) => symbol.trim().toUpperCase())
            .filter((symbol) =>
                symbol.length >= SYMBOL_VALIDATION.MIN_LENGTH
                && symbol.length <= SYMBOL_VALIDATION.MAX_LENGTH
                && SYMBOL_VALIDATION.PATTERN.test(symbol)),
    )].slice(0, COMPARE_STOCKS_MAX);
    // Next conserva la vista al cambiar solo la query. Cambiar la lista
    // normalizada debe volver a sembrar la bandeja, no reutilizar la anterior.
    return <CompareView key={initialSymbols.join(',')} initialSymbols={initialSymbols} />;
}

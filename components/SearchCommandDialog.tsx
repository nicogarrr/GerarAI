"use client"

import { formatCompanyName } from '@/lib/format';
import { useEffect, useState, useCallback, useMemo, useRef } from "react"
import { useRouter } from "next/navigation"
import { CommandDialog, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { BookOpen, CornerDownLeft, History, Loader2, Terminal, TrendingUp } from "lucide-react";
import { searchStocksWithStatus } from "@/lib/actions/finnhub.actions";
import { loadPopularStocks } from "@/lib/popular-stocks-loader";
import { fetchPopularStocks } from "@/lib/search/popular-stocks-fetch";
import { isNextRedirectError } from "@/lib/types/errors";
import { flattenNavItems, ROUTE_CATALOG, SYMBOL_VALIDATION } from "@/lib/constants";
import { useLocale, useT } from "@/lib/i18n/client";
import { navItemMatchesSearch, navSectionMatchesSearch } from "@/lib/search/nav-search";
import { closeSearchCommand } from "@/lib/search/search-command-store";
import { parseTickerCommand } from "@/lib/research/ticker-commands";
import { hashFromHref, scrollToHashAnchor } from "@/lib/search/scroll-to-hash";
import { etiquetaTipoInstrumento } from "@/lib/labels";
import { paletteListMaxHeight } from "@/lib/search/palette-fit";
import { boostPriorityStocks, loadRecentStocks, saveRecentStock, type RecentStock } from "@/lib/search/recent-stocks";
import { fetchPrioritySymbols } from "@/lib/search/priority-symbols-fetch";

/**
 * Paleta de busqueda (cmdk + proveedor Finnhub): solo se descarga al abrir
 * el buscador. El gatillo, el atajo Ctrl+K y el owner único viven en
 * SearchCommand.tsx (eager); este chunk (~42 KB gzip) sale del bundle
 * inicial de TODAS las páginas autenticadas.
 */
export default function SearchCommandDialog({ open, initialStocks, getFocusTarget, onNavigate }: SearchCommandDialogProps) {
    const t = useT();
    const locale = useLocale();
    const router = useRouter()
    const [searchTerm, setSearchTerm] = useState("")
    const [loading, setLoading] = useState(false)
    // Carga de populares, APARTE de la búsqueda: antes compartían el mismo
    // flag `loading` y el diálogo entero se quedaba en «Cargando acciones…»
    // mientras llegaban las populares (auditoría 6: más de 23 s), tapando
    // los resultados previos y las secciones navegables locales, que no
    // dependen del proveedor. Ahora solo la búsqueda usa `loading`.
    const [popularLoading, setPopularLoading] = useState(false)
    const [popularError, setPopularError] = useState(false)
    const [searchError, setSearchError] = useState(false)
    const [selectedValue, setSelectedValue] = useState("")
    // Populares: si no llegan por props (el shell ya no las bloquea en el
    // primer byte), se cargan perezosamente al abrir el buscador. La cache
    // es COMPARTIDA a nivel de modulo (loadPopularStocks): las instancias
    // de desktop, icono movil y drawer no repiten la rafaga Finnhub entre
    // si, y un fallo o un cierre a mitad de carga se reintenta en la
    // siguiente apertura (la lista vacia tras fallo nunca es permanente).
    const [popular, setPopular] = useState<StockWithWatchlistStatus[]>(initialStocks ?? []);
    const [stocks, setStocks] = useState<StockWithWatchlistStatus[]>([]);
    // Lo tuyo primero: recientes (localStorage, solo fichas abiertas de
    // verdad desde aqui) y simbolos de cartera/seguimiento (una llamada
    // al abrir, no por tecla). Sin ellos el buscador funciona igual.
    const [recents, setRecents] = useState<RecentStock[]>([]);
    const [priority, setPriority] = useState<{ portfolio: Set<string>; watchlist: Set<string> }>(
        { portfolio: new Set(), watchlist: new Set() },
    );
    const searchTimeoutRef = useRef<NodeJS.Timeout | null>(null);
    // Alto de la lista según el viewport VISIBLE: en iOS el teclado no
    // encoge dvh y la lista (55dvh) quedaba bajo el teclado (A21 móvil,
    // hueco abierto). Sin visualViewport queda el CSS de siempre.
    const [listMaxHeight, setListMaxHeight] = useState<number | null>(null);
    useEffect(() => {
        if (!open || typeof window === 'undefined') return;
        const vv = window.visualViewport;
        if (!vv) return;
        const measure = () => setListMaxHeight(paletteListMaxHeight({
            visualHeight: vv.height,
            offsetTop: vv.offsetTop,
            layoutHeight: window.innerHeight,
        }));
        measure();
        vv.addEventListener('resize', measure);
        vv.addEventListener('scroll', measure);
        window.addEventListener('resize', measure);
        return () => {
            vv.removeEventListener('resize', measure);
            vv.removeEventListener('scroll', measure);
            window.removeEventListener('resize', measure);
        };
    }, [open]);
    const abortControllerRef = useRef<AbortController | null>(null);

    const isDialogOpen = open;

    const isSearchMode = !!searchTerm.trim();

    const recentStocks: StockWithWatchlistStatus[] = recents.map((row) => ({
        ...row, isInWatchlist: priority.watchlist.has(row.symbol),
    }));
    const popularStocks = popular
        .filter((stock) => !recentStocks.some((recent) => recent.symbol === stock.symbol.toUpperCase()))
        .slice(0, 10);
    const displayStocks = isSearchMode
        ? boostPriorityStocks(stocks, searchTerm, {
            portfolio: priority.portfolio,
            watchlist: priority.watchlist,
            recents: recents.map((row) => row.symbol),
        })
        : popularStocks;
    const priorityLabel = (symbol: string): string | null => {
        const sym = symbol.toUpperCase();
        if (priority.portfolio.has(sym)) return t('ui.command.inPortfolio');
        if (priority.watchlist.has(sym)) return t('ui.command.inWatchlist');
        if (isSearchMode && recents.some((row) => row.symbol === sym)) return t('ui.command.recentBadge');
        return null;
    };
    const providerLoading = isSearchMode ? loading : popularLoading;
    const providerError = isSearchMode ? searchError : popularError;
    const visibleRoutes = ROUTE_CATALOG.flatMap((section) => {
        const sectionTitle = section.titleKey ? t(section.titleKey) : '';
        const resolvedItems = flattenNavItems([section]).map((item) => ({
            item,
            label: t(item.labelKey),
            haystacks: [
                sectionTitle,
                t(item.labelKey),
                item.searchAliasKey ? t(item.searchAliasKey) : '',
                item.descriptionKey ? t(item.descriptionKey) : '',
            ],
        }));
        if (isSearchMode && !navSectionMatchesSearch(resolvedItems.map(({ haystacks }) => haystacks), searchTerm)) return [];
        const items = resolvedItems.filter(({ haystacks }) => !isSearchMode || navItemMatchesSearch(haystacks, searchTerm));
        return items.length ? [{ section, sectionTitle, items }] : [];
    });

    // Comandos de ficha tipo terminal: "ASTS FA" / "ASTS N"... Con codigo
    // exacto el comando ES el primer resultado (Enter lo abre, regla #1518);
    // con prefijo parcial van en el mismo grupo de empresas, tras las acciones.
    // El texto recortado: un espacio final («tes ») no abre el modo de
    // comandos de ficha; la búsqueda también va recortada.
    const commandQuery = useMemo(() => parseTickerCommand(searchTerm.trim()), [searchTerm]);
    // Par {ticker, comando} estable para el render: permite narrow de TS en
    // los callbacks JSX sin aserciones no nulas.
    const exactCommand = commandQuery?.exact
        ? { ticker: commandQuery.ticker, command: commandQuery.exact }
        : null;

    // Ir directo a la ficha de lo escrito si tiene forma de ticker y la
    // búsqueda no lo devuelve tal cual (proveedor caído o sin clave, ticker
    // poco común, mercado no cubierto). Antes «KO» sin sugerencias acababa en
    // «Sin resultados» y no había forma de llegar a la ficha desde aquí.
    const typedSymbol = searchTerm.trim().toUpperCase();
    const directSymbol = !commandQuery
        && typedSymbol.length >= SYMBOL_VALIDATION.MIN_LENGTH
        && typedSymbol.length <= SYMBOL_VALIDATION.MAX_LENGTH
        && SYMBOL_VALIDATION.PATTERN.test(typedSymbol)
        && !displayStocks.some((stock) => stock.symbol.toUpperCase() === typedSymbol)
        ? typedSymbol
        : null;

    const handleSearch = useCallback(async (query: string) => {
        // Cancelar búsqueda anterior si existe
        if (abortControllerRef.current) {
            abortControllerRef.current.abort();
        }

        // Crear nuevo AbortController para esta búsqueda
        const controller = new AbortController();
        abortControllerRef.current = controller;

        setLoading(true);
        setSearchError(false);
        try {
            const result = await searchStocksWithStatus(query.trim());

            // Solo actualizar si el request no fue cancelado. Un fallo del
            // proveedor NO es "sin resultados" (F215): se señala el error y
            // se conservan los resultados de esta misma consulta.
            if (!controller.signal.aborted) {
                if (result.status === 'error') {
                    setSearchError(true);
                } else {
                    setStocks(result.stocks);
                    // No fijar la seleccion aqui: el valor por defecto del
                    // Command ya apunta al primer resultado VISIBLE (con el
                    // impulso cartera/seguimiento/reciente aplicado y el
                    // comando exacto primero si lo hay). Fijarla al primer
                    // resultado crudo dejaria Enter en otra fila.
                }
            }
        } catch (error: unknown) {
            // Ignorar errores de cancelación; ante un fallo real, mostrar el
            // error honesto SIN vaciar los resultados anteriores. El redirect
            // de Next se re-lanza (forma parte de la navegación).
            const aborted = error instanceof Error && error.name === 'AbortError';
            if (!aborted && !controller.signal.aborted) {
                if (isNextRedirectError(error)) throw error;
                // Superficie ÚNICA: el indicador inline role="alert" dentro de
                // la paleta (donde está la atención y reintentar es seguir
                // escribiendo). Un toast encima duplicaba el aviso.
                setSearchError(true);
            }
        } finally {
            if (!controller.signal.aborted) {
                setLoading(false);
            }
        }
    }, []);

    // Debounce efectivo
    useEffect(() => {
        // Limpiar timeout anterior
        if (searchTimeoutRef.current) {
            clearTimeout(searchTimeoutRef.current);
        }

        // Cancelar request anterior
        if (abortControllerRef.current) {
            abortControllerRef.current.abort();
        }

        const trimmedQuery = searchTerm.trim();

        // La búsqueda vacía la resuelve el onValueChange del input (evento);
        // aquí solo hay debounce de búsquedas reales.
        if (!trimmedQuery) {
            return;
        }

        // Establecer nuevo timeout
        searchTimeoutRef.current = setTimeout(() => {
            handleSearch(trimmedQuery);
        }, 300);

        // Cleanup
        return () => {
            if (searchTimeoutRef.current) {
                clearTimeout(searchTimeoutRef.current);
            }
            if (abortControllerRef.current) {
                abortControllerRef.current.abort();
            }
        };
    }, [searchTerm, handleSearch]);

    // Limpiar cuando se cierra el diálogo: ajuste durante el render (el
    // patrón documentado de "reset de estado al cambiar un valor"), no un
    // efecto con setState síncrono.
    const [wasOpen, setWasOpen] = useState(isDialogOpen);
    if (wasOpen !== isDialogOpen) {
        setWasOpen(isDialogOpen);
        if (!isDialogOpen) {
            setSearchTerm("");
            setStocks([]);
            setSearchError(false);
            setPopularError(false);
            setLoading(false);
            setSelectedValue("");
        }
    }
    const go = useCallback((href: string) => {
        closeSearchCommand();
        setSearchTerm("");
        // Al elegir un destino se cierra también el menú que contiene la
        // paleta. Escape solo cierra la paleta y vuelve al menú.
        onNavigate?.();
        router.push(href);
        // El App Router no desplaza al ancla en navegaciones a la MISMA ruta
        // (bug 22-oct-2026: «MSFT GP» fijaba #grafico sin mover la vista);
        // scroll propio con reintentos cortos (lib/search/scroll-to-hash).
        const hash = hashFromHref(href);
        if (hash) scrollToHashAnchor(hash);
    }, [router, onNavigate]);

    // Navegación de un solo disparo por apertura:
    // cmdk solo dispara onSelect en `click`, y en navegador real ese clic
    // puede perderse entre el cierre del diálogo y la navegación (en jsdom
    // el clic sintético sí llega, por eso los tests no lo veían). Navegar
    // ya en `mousedown` (botón primario) hace la selección inmune a ese
    // hueco: el gesto empieza a navegar antes de que nada pueda tragarse
    // el clic. El guard evita navegar dos veces si llegan mousedown y
    // click/onSelect (o Enter) para el mismo resultado. PERO el guard no
    // puede bloquear un reintento deliberado: si el primer disparo no
    // navegó (la URL sigue sin ser el destino), un segundo gesto pasado
    // el hueco del primero (500 ms) vuelve a intentarlo (A11 vivo: «ASTS
    // FA» no navegó ni con tap ni con Enter en la misma apertura).
    const navigatedRef = useRef<{ href: string; at: number } | null>(null);
    const goOnce = useCallback((href: string) => {
        const prev = navigatedRef.current;
        if (prev && prev.href === href && Date.now() - prev.at < 500) return;
        if (prev && prev.href === href) {
            const current = `${window.location.pathname}${window.location.search}`;
            if (current === href.split('#')[0]) return;
        }
        navigatedRef.current = { href, at: Date.now() };
        go(href);
    }, [go]);

    useEffect(() => {
        if (!isDialogOpen) {
            if (searchTimeoutRef.current) {
                clearTimeout(searchTimeoutRef.current);
            }
            if (abortControllerRef.current) {
                abortControllerRef.current.abort();
            }
            return;
        }
        // Nueva apertura, nuevo disparo: el guard de goOnce solo vale para
        // la apertura en curso.
        navigatedRef.current = null;
        setRecents(loadRecentStocks());
        // GET propio (patron populares): si falla, degrada a sin impulso.
        let priorityActive = true;
        fetchPrioritySymbols()
            .then((symbols) => {
                if (!priorityActive) return;
                setPriority({
                    portfolio: new Set(symbols.portfolio),
                    watchlist: new Set(symbols.watchlist),
                });
            })
            .catch(() => { /* sin impulso: el buscador sigue igual */ });
        // Carga perezosa de las populares. Si ya hay lista (props o cache
        // compartida resuelta antes), no hace falta pedir nada; si no, se
        // pide a la cache compartida (gratis si otra instancia ya la tiene)
        // y cualquier fallo se reintenta en la proxima apertura.
        if (popular.length > 0) return () => { priorityActive = false; };
        let active = true;
        // El estado de carga arranca fuera del cuerpo síncrono del efecto.
        queueMicrotask(() => {
            if (active) {
                setPopularLoading(true);
                setPopularError(false);
            }
        });
        loadPopularStocks(fetchPopularStocks)
            .then((list) => {
                if (!active) return;
                setPopular(list);
                setPopularError(false);
            })
            .catch((error: unknown) => {
                // Fallo de proveedor/red: indicador explicito (no confundir
                // con "no hay acciones") y la proxima apertura reintenta —
                // la cache compartida nunca guarda fallos.
                if (active && !isNextRedirectError(error)) {
                    setPopularError(true);
                }
            })
            .finally(() => {
                if (active) setPopularLoading(false);
            });
        return () => {
            active = false;
            priorityActive = false;
        };
    }, [isDialogOpen, popular.length]);

    const handleSelectStock = useCallback((symbol: string, stock?: RecentStock) => {
        // Guardar sin tocar el estado: el dialogo se cierra al navegar y
        // la proxima apertura lee los recientes; re-renderizar aqui
        // moveria la fila de grupo bajo el mismo gesto (mousedown+click).
        if (stock) saveRecentStock(stock);
        goOnce(`/research/${symbol.toUpperCase()}`);
    }, [goOnce]);

    // mousedown con el botón primario navega igual que onSelect (ver goOnce).
    const handleMouseDownNavigate = useCallback((event: React.MouseEvent, href: string) => {
        if (event.button !== 0) return;
        goOnce(href);
    }, [goOnce]);
    const handleMouseDownStock = useCallback((event: React.MouseEvent, symbol: string, stock?: RecentStock) => {
        if (event.button !== 0) return;
        handleSelectStock(symbol, stock);
    }, [handleSelectStock]);

    // Prefetch de la ficha al pasar el cursor o enfocar: navegación instantánea
    const handlePrefetchStock = useCallback((symbol: string) => {
        router.prefetch(`/research/${symbol.toUpperCase()}`);
    }, [router]);

    // A6-buscador: UN SOLO grupo de empresas.
    // Antes la misma empresa salia en tres grupos («Resultados», «Comandos
    // de {ticker}», «Ficha») y las secciones de navegacion se mezclaban con
    // ellas. Ahora acciones, comandos parciales de ficha y «abrir la ficha
    // de X» van en un unico CommandGroup; la cuenta del encabezado suma
    // todos sus elementos. El comando exacto («NVDA FA») sigue en su propio
    // grupo primero: Enter lo abre (regla #1518) y no depende del proveedor.
    const partialCommands = commandQuery && !commandQuery.exact
        ? commandQuery.matches.map((cmd) => ({ cmd, ticker: commandQuery.ticker }))
        : [];
    // A18 (unificar buscadores): la paleta y /search eran el mismo gesto con
    // dos destinos sin puente. Con consulta escrita, la paleta ofrece la
    // fila de biblioteca que aterriza en /search?q= (documentos/evidencia),
    // debajo de las empresas para no cambiar el primer resultado ni Enter.
    // Con comando exacto de ficha («NVDA FA») no se ofrece: es modo terminal.
    const trimmedSearch = searchTerm.trim();
    const libraryHref = trimmedSearch && !exactCommand
        ? `/search?q=${encodeURIComponent(trimmedSearch)}`
        : null;
    const companyCount = displayStocks.length + partialCommands.length + (directSymbol ? 1 : 0);
    // Una sola acción de ticker directo, incluido cuando falla el proveedor.
    const directSymbolItem = directSymbol ? (
        <CommandItem
            value={`direct:${directSymbol}`}
            onSelect={() => handleSelectStock(directSymbol)}
            onMouseDown={(event) => handleMouseDownStock(event, directSymbol)}
            onMouseEnter={() => handlePrefetchStock(directSymbol)}
            className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
        >
            <TrendingUp aria-hidden="true" className="h-4 w-4 text-teal-400" />
            <div className="min-w-0 flex-1">
                <div className="search-item-name truncate">Abrir la ficha de «{directSymbol}»</div>
                <div className="text-sm text-gray-500">{t('ui.command.directSymbol')}</div>
            </div>
            <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-gray-600" />
        </CommandItem>
    ) : null;

    return (
            <CommandDialog
                open={open}
                commandProps={{shouldFilter:false, value:selectedValue || (exactCommand ? `cmd:${exactCommand.command.code}` : !isSearchMode && recentStocks[0] ? `stock:${recentStocks[0].symbol}` : displayStocks[0] ? `stock:${displayStocks[0].symbol}` : directSymbol ? `direct:${directSymbol}` : undefined), onValueChange:setSelectedValue}}
                onOpenChange={(nextOpen) => { if (!nextOpen) closeSearchCommand(); }}
                onCloseAutoFocus={(event) => {
                    event.preventDefault();
                    getFocusTarget()?.focus();
                }}
                className="search-dialog surface-elevated z-[70]"
                overlayClassName="z-[70]"
                title={t('ui.command.title')}
                description={t('ui.command.subtitle')}
            >
                <div className="search-field">
                    <CommandInput
                        value={searchTerm}
                        onValueChange={(value) => {
                            setSearchTerm(value);
                            abortControllerRef.current?.abort();
                            setSearchError(false);
                            setSelectedValue("");
                            setLoading(Boolean(value.trim()));
                            // Una consulta distinta invalida también las filas YA pintadas:
                            // ni Enter ni un toque deben abrir el ticker anterior durante
                            // el debounce o si falla el proveedor.
                            if (value.trim().toUpperCase() !== typedSymbol) setStocks([]);
                        }}
                        onKeyDown={(event) => {
                            // Con un comando exacto tecleado («ASTS FA»)
                            // Enter lo abre (regla #1518) sin depender de la
                            // selección interna de cmdk: el hover o las
                            // flechas la mueven a otro ítem y el `value`
                            // controlado solo la resincroniza cuando cambia,
                            // así que Enter podía acabar en otro destino o en
                            // ninguno (A11 vivo: ni tap ni Enter navegaron).
                            // Sin comando exacto, Enter sigue el camino
                            // normal de cmdk.
                            if (exactCommand && event.key === 'Enter') {
                                event.preventDefault();
                                event.stopPropagation();
                                goOnce(exactCommand.command.href(exactCommand.ticker));
                            }
                        }}
                        autoCapitalize="none"
                        autoCorrect="off"
                        spellCheck={false}
                        enterKeyHint="search"
                        placeholder={t('ui.command.inputPlaceholder')}
                        aria-label={t('ui.command.inputAria')}
                        className="search-input"
                    />
                    {loading && <Loader2 aria-hidden="true" className="search-loader" />}
                </div>
                <CommandList className="search-list" style={listMaxHeight ? { maxHeight: listMaxHeight } : undefined}>
                    {/* El comando exacto NO depende del proveedor de busqueda:
                        se muestra aunque Finnhub este cargando o haya fallado,
                        porque es una ruta local de la app. */}
                    {exactCommand ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-gray-400" heading={t('search.command.heading')}>
                                    <CommandItem
                                        key={exactCommand.command.code}
                                        value={`cmd:${exactCommand.command.code}`}
                                        onSelect={() => goOnce(exactCommand.command.href(exactCommand.ticker))}
                                        onMouseDown={(event) => handleMouseDownNavigate(event, exactCommand.command.href(exactCommand.ticker))}
                                        onMouseEnter={() => router.prefetch(exactCommand.command.href(exactCommand.ticker).split('#')[0])}
                                        className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
                                    >
                                        <Terminal aria-hidden="true" className="h-4 w-4 text-teal-400" />
                                        <div className="min-w-0 flex-1">
                                            <div className="search-item-name truncate font-mono">{exactCommand.ticker} {exactCommand.command.code}</div>
                                            <div className="text-sm text-gray-500">{t(exactCommand.command.labelKey)}</div>
                                        </div>
                                        <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-gray-600" />
                                    </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {providerLoading && displayStocks.length === 0 ? (
                        <div role="status" className="search-list-indicator">{t('ui.command.loading')}</div>
                    ) : null}
                    {providerError ? (
                        <div role="alert" className="search-list-indicator">{t('ui.command.error')}</div>
                    ) : null}
                    {!providerLoading && !providerError && companyCount === 0 && recentStocks.length === 0 && !exactCommand && !libraryHref
                        && (!isSearchMode || visibleRoutes.length === 0) ? (
                        <div className="search-list-indicator">
                            {isSearchMode ? t('ui.search.noResults') : t('ui.command.noStocks')}
                        </div>
                    ) : null}
                    {!isSearchMode && recentStocks.length > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-gray-400" heading={t('ui.command.recentGroup')}>
                            {recentStocks.map(stock => (
                                <CommandItem
                                    key={`recent:${stock.symbol}`}
                                    value={`stock:${stock.symbol}`}
                                    onSelect={() => handleSelectStock(stock.symbol, stock)}
                                    onMouseDown={(event) => handleMouseDownStock(event, stock.symbol, stock)}
                                    onMouseEnter={() => handlePrefetchStock(stock.symbol)}
                                    className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
                                >
                                    <History aria-hidden="true" className="h-4 w-4 text-gray-500" />
                                    <div className="min-w-0 flex-1">
                                        <div className="search-item-name line-clamp-2 break-words" title={formatCompanyName(stock.name, locale)}>{formatCompanyName(stock.name, locale)}</div>
                                        <div className="text-sm text-gray-500">{stock.symbol}{stock.exchange ? ` | ${stock.exchange}` : ''}{priorityLabel(stock.symbol) ? ` | ${priorityLabel(stock.symbol)}` : ''}</div>
                                    </div>
                                    <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-gray-600" />
                                </CommandItem>
                            ))}
                        </CommandGroup>
                    ) : null}
                    {companyCount > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-gray-400" heading={t('ui.command.companiesCount', { n: companyCount })}>
                            {displayStocks.map(stock => (
                                <CommandItem
                                    key={stock.symbol}
                                    value={`stock:${stock.symbol}`}
                                    onSelect={() => handleSelectStock(stock.symbol, stock)}
                                    onMouseDown={(event) => handleMouseDownStock(event, stock.symbol, stock)}
                                    onMouseEnter={() => handlePrefetchStock(stock.symbol)}
                                    className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
                                >
                                    <TrendingUp aria-hidden="true" className="h-4 w-4 text-gray-500" />
                                    <div className="min-w-0 flex-1">
                                        <div className="search-item-name line-clamp-2 break-words" title={formatCompanyName(stock.name, locale)}>{formatCompanyName(stock.name, locale)}</div>
                                        <div className="text-sm text-gray-500">{stock.symbol} | {stock.exchange} | {etiquetaTipoInstrumento(stock.type, locale)}{priorityLabel(stock.symbol) ? ` | ${priorityLabel(stock.symbol)}` : ''}</div>
                                        {stock.fichaCoverage === 'unknown' ? (
                                            <div className="mt-0.5 text-xs text-gray-500">{t('ui.command.unverifiedCoverage')}</div>
                                        ) : null}
                                    </div>
                                </CommandItem>
                            ))}
                            {partialCommands.map(({ cmd, ticker }) => (
                                <CommandItem
                                    key={cmd.code}
                                    value={`cmd:${cmd.code}`}
                                    onSelect={() => goOnce(cmd.href(ticker))}
                                    onMouseDown={(event) => handleMouseDownNavigate(event, cmd.href(ticker))}
                                    onMouseEnter={() => router.prefetch(cmd.href(ticker).split('#')[0])}
                                    className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
                                >
                                    <Terminal aria-hidden="true" className="h-4 w-4 text-gray-500" />
                                    <div className="min-w-0 flex-1">
                                        <div className="search-item-name truncate font-mono">{ticker} {cmd.code}</div>
                                        <div className="text-sm text-gray-500">{t(cmd.labelKey)}</div>
                                    </div>
                                </CommandItem>
                            ))}
                            {directSymbolItem}
                        </CommandGroup>
                    ) : null}
                    {libraryHref ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-gray-400" heading={t('ui.command.libraryGroup')}>
                            <CommandItem
                                value={`library:${trimmedSearch}`}
                                onSelect={() => goOnce(libraryHref)}
                                onMouseDown={(event) => handleMouseDownNavigate(event, libraryHref)}
                                onMouseEnter={() => router.prefetch(libraryHref)}
                                className="search-item-link min-h-11 w-full text-left aria-selected:bg-teal-950/60 aria-selected:ring-1 aria-selected:ring-inset aria-selected:ring-teal-700"
                            >
                                <BookOpen aria-hidden="true" className="h-4 w-4 text-teal-400" />
                                <div className="min-w-0 flex-1">
                                    <div className="search-item-name truncate">{t('ui.command.librarySearch', { query: trimmedSearch })}</div>
                                    <div className="text-sm text-gray-500">{t('ui.command.librarySearchHint')}</div>
                                </div>
                                <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-gray-600" />
                            </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {visibleRoutes.map(({ section, sectionTitle, items }) => (
                        <CommandGroup
                            key={section.titleKey ?? section.items[0]?.href}
                            heading={sectionTitle}
                            className="[&_[cmdk-group-heading]]:px-4 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wide [&_[cmdk-group-heading]]:text-gray-500"
                        >
                            {items.map(({ item, label, haystacks }) => (
                                <CommandItem
                                    key={item.href}
                                    value={`ir ${label}`}
                                    keywords={haystacks.filter(Boolean)}
                                    onSelect={() => goOnce(item.href)}
                                    onMouseDown={(event) => handleMouseDownNavigate(event, item.href)}
                                    onMouseEnter={() => router.prefetch(item.href)}
                                    className="flex min-h-11 items-center gap-2 px-4"
                                >
                                    {item.icon && <item.icon aria-hidden="true" className="h-4 w-4 text-gray-500" />}
                                    <span className="flex-1 truncate">{label}</span>
                                    <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-gray-600" />
                                </CommandItem>
                            ))}
                        </CommandGroup>
                    ))}
                </CommandList>
            </CommandDialog>

    )
}

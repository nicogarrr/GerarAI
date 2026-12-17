"use client"

import { formatCompanyName } from '@/lib/format';
import { useEffect, useState, useCallback, useMemo, useRef } from "react"
import { useRouter } from "next/navigation"
import { CommandDialog, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { BookOpen, CornerDownLeft, Loader2, Scale, Star, Terminal, TrendingUp, X } from "lucide-react";
import { searchStocksWithStatus } from "@/lib/actions/finnhub.actions";
import { loadPopularStocks } from "@/lib/popular-stocks-loader";
import { fetchPopularStocks } from "@/lib/search/popular-stocks-fetch";
import { isNextRedirectError } from "@/lib/nav/next-redirect";
import { flattenNavItems, ROUTE_CATALOG } from "@/lib/constants";
import { useLocale, useT } from "@/lib/i18n/client";
import { useExperienceMode } from "@/components/ui/experience-mode";
import { plainDescriptionKey, plainLabelKey } from "@/lib/ui/experience-mode";
import { mergeNavGroups, navExactMatch, navItemMatchesSearch, navSectionMatchesSearch, orderNavGroupsExactFirst } from "@/lib/search/nav-search";
import { dedupeStocksBySymbol } from "@/lib/search/rank-search-results";
import { directSymbolFor } from "@/lib/search/direct-symbol";
import { closeSearchCommand } from "@/lib/search/search-command-store";
import { parseTickerCommand } from "@/lib/research/ticker-commands";
import { hashFromHref, scrollToHashAnchor } from "@/lib/search/scroll-to-hash";
import { etiquetaTipoInstrumento } from "@/lib/search/instrument-label";
import { paletteListMaxHeight } from "@/lib/search/palette-fit";
import { boostPriorityStocks, clearRecentStocks, loadRecentStocks, restoreTickerCaseInName, saveRecentStock, type RecentStock } from "@/lib/search/recent-stocks";
import { loadCompareStocks, loadFavoriteStocks, toggleCompareStock, toggleFavoriteStock, type SavedStock } from "@/lib/search/saved-stocks";
import { fetchPrioritySymbols } from "@/lib/search/priority-symbols-fetch";
import { withSearchDeadline } from "@/lib/search/search-deadline";

/**
 * Paleta de busqueda (cmdk + proveedor Finnhub): solo se descarga al abrir
 * el buscador. El gatillo, el atajo Ctrl+K y el owner único viven en
 * SearchCommand.tsx (eager); este chunk (~42 KB gzip) sale del bundle
 * inicial de TODAS las páginas autenticadas.
 */
export default function SearchCommandDialog({ open, initialStocks, getFocusTarget, onNavigate }: SearchCommandDialogProps) {
    const t = useT();
    const mode = useExperienceMode();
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
    // Consulta ya resuelta por el proveedor (ok): si volvió vacía, lo
    // tecleado no existe como empresa y no se ofrece su ficha directa.
    const [settledQuery, setSettledQuery] = useState("")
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
    // Favoritos (estrella) y bandeja del comparador (balanza): marcas a
    // mano persistentes en este navegador (lib/search/saved-stocks). Se
    // leen al abrir y se actualizan en el acto al tocarlas, sin cerrar
    // la paleta: marcar varias empresas seguidas es el gesto normal.
    const [favorites, setFavorites] = useState<SavedStock[]>([]);
    const [compare, setCompare] = useState<SavedStock[]>([]);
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

    const favoriteStocks: StockWithWatchlistStatus[] = favorites.map((row) => ({
        ...row, isInWatchlist: priority.watchlist.has(row.symbol),
    }));
    // Un favorito no se repite en Recientes ni en Populares: cada empresa
    // sale una sola vez en la paleta vacía (duplicados = ruido, A6). La
    // deduplicación es por ENTIDAD, no solo por símbolo exacto: favorito
    // MSFT y reciente/popular MSFT.MX (mismo nombre) es la misma empresa
    // en dos grupos. Se conserva la primera aparición (favorito manda
    // sobre reciente, reciente sobre popular).
    const recentCandidates: StockWithWatchlistStatus[] = recents.map((row) => ({
        ...row, isInWatchlist: priority.watchlist.has(row.symbol),
    }));
    const recentStocks = dedupeStocksBySymbol([...favoriteStocks, ...recentCandidates])
        .filter((row) => !favoriteStocks.includes(row));
    const popularStocks = dedupeStocksBySymbol([...favoriteStocks, ...recentStocks, ...popular])
        .filter((row) => popular.includes(row))
        .slice(0, 10);
    // Una fila por empresa: el proveedor puede repetir símbolo (también con
    // otra capitalización) y la paleta lo pintaba dos veces inflando la
    // cuenta. La primera aparición manda (ya trae prioridad/relevancia).
    const displayStocks = dedupeStocksBySymbol(isSearchMode
        ? boostPriorityStocks(stocks, searchTerm, {
            portfolio: priority.portfolio,
            watchlist: priority.watchlist,
            recents: recents.map((row) => row.symbol),
            favorites: favorites.map((row) => row.symbol),
        })
        : popularStocks);
    const priorityLabel = (symbol: string): string | null => {
        const sym = symbol.toUpperCase();
        if (priority.portfolio.has(sym)) return t('ui.command.inPortfolio');
        if (priority.watchlist.has(sym)) return t('ui.command.inWatchlist');
        if (favorites.some((row) => row.symbol === sym)) return t('ui.command.favoriteBadge');
        if (compare.some((row) => row.symbol === sym)) return t('ui.command.inCompare');
        if (isSearchMode && recents.some((row) => row.symbol === sym)) return t('ui.command.recentBadge');
        return null;
    };
    const providerLoading = isSearchMode ? loading : popularLoading;
    const providerError = isSearchMode ? searchError : popularError;
    // El título del grupo NO casa por destino: buscar «principal» devolvía
    // Inicio y Explorar sin relación con lo tecleado, y «cartera» volcaba
    // los once destinos del grupo. Casa la etiqueta, el alias (Cartera,
    // Tesis, Diario de decisiones…) y la descripción de cada destino.
    // Los grupos con el mismo encabezado se fusionan («Principal» salía
    // dos veces: dos secciones del catálogo comparten título).
    const mergedRoutes = mergeNavGroups(ROUTE_CATALOG.flatMap((section) => {
        const sectionTitle = section.titleKey ? t(section.titleKey) : '';
        const resolvedItems = flattenNavItems([section]).map((item) => {
            const aliases = [
                ...(item.searchAliasKey ? [t(item.searchAliasKey)] : []),
                ...(item.searchAliasKeys ?? []).map((key) => t(key)),
            ];
            return {
                item,
                label: t(plainLabelKey(item.labelKey, mode)),
                // Exacto = etiqueta o alias («tesis», «diario», «notas»);
                // la descripción solo casa, nunca manda sobre empresas.
                exactHaystacks: [t(item.labelKey), t(plainLabelKey(item.labelKey, mode)), ...aliases],
                haystacks: [
                    t(item.labelKey),
                    t(plainLabelKey(item.labelKey, mode)),
                    ...aliases,
                    item.descriptionKey ? t(item.descriptionKey) : '',
                    item.descriptionKey ? t(plainDescriptionKey(item.descriptionKey, mode)) : '',
                ],
            };
        });
        if (isSearchMode && !navSectionMatchesSearch(resolvedItems.map(({ haystacks }) => haystacks), searchTerm)) return [];
        const items = resolvedItems.filter(({ haystacks }) => !isSearchMode || navItemMatchesSearch(haystacks, searchTerm));
        return items.length ? [{ section, sectionTitle, items }] : [];
    }));
    // Sección exacta («tesis», «diario», «notas», «cartera»): la sección
    // manda sobre las empresas homónimas, abre la lista de rutas (su grupo
    // y su destino primero, no solo «rutas antes que empresas») y no se
    // ofrece pseudo-símbolo directo.
    const exactNavItem = isSearchMode
        ? mergedRoutes.flatMap(({ items }) => items).find(({ exactHaystacks }) => navExactMatch(exactHaystacks, searchTerm))
        : undefined;
    const visibleRoutes = orderNavGroupsExactFirst(mergedRoutes, exactNavItem?.item.href);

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
    const settledEmpty = settledQuery === typedSymbol && typedSymbol.length > 0
        && stocks.length === 0 && !searchError && !loading;
    // El directo solo cuando el proveedor ya respondió a ESTA consulta (o
    // falló: ahí es el único camino a la ficha). Antes salía durante el
    // debounce/carga y era el destino por defecto de Enter: teclear
    // «zzzqqq» y pulsar Enter rápido abría la ficha inexistente (y su
    // pestaña) antes de saber que no había resultados.
    const searchSettledForTyped = !loading && (searchError || settledQuery === typedSymbol);
    const directSymbol = !commandQuery && !settledEmpty && searchSettledForTyped
        ? directSymbolFor(searchTerm, displayStocks, Boolean(exactNavItem))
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
            // Tope de espera propio: la server action no acepta señal y
            // con el motor degradado la paleta colgaba en «Cargando…» sin
            // límite. Al vencer, el catch pinta el error honesto (y la
            // vía directa por símbolo); la respuesta tardía se descarta.
            const result = await withSearchDeadline(
                () => searchStocksWithStatus(query.trim()),
                undefined,
                controller.signal,
            );

            // Solo actualizar si el request no fue cancelado. Un fallo del
            // proveedor NO es "sin resultados" (F215): se señala el error y
            // se conservan los resultados de esta misma consulta.
            if (!controller.signal.aborted) {
                if (result.status === 'error') {
                    setSearchError(true);
                    setSettledQuery("");
                } else {
                    setStocks(result.stocks);
                    setSettledQuery(query.trim().toUpperCase());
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
        setFavorites(loadFavoriteStocks());
        setCompare(loadCompareStocks());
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
    // La cuenta del encabezado es de EMPRESAS: el pseudo-símbolo directo y
    // los comandos parciales no son empresas («Microsoft» contaba 2).
    const companyCount = displayStocks.length;
    const companyGroupCount = companyCount + partialCommands.length + (directSymbol ? 1 : 0);
    // La identidad (ticker y mercado) precede al nombre: dos cotizaciones de
    // la misma empresa no se distinguen solo por su posición en la lista.
    const toggleFavorite = (stock: StockWithWatchlistStatus) => {
        setFavorites(toggleFavoriteStock(stock));
    };
    const toggleCompare = (stock: StockWithWatchlistStatus) => {
        setCompare(toggleCompareStock(stock));
    };
    const stockSummary = (stock: StockWithWatchlistStatus) => {
        const isFavorite = favorites.some((row) => row.symbol === stock.symbol.toUpperCase());
        const inCompare = compare.some((row) => row.symbol === stock.symbol.toUpperCase());
        // Nombre guardado = símbolo (perfil sin nombre): no title-casearlo
        // («AAPL» salía «Aapl» en Recientes); se muestra el símbolo tal cual.
        // Y si el nombre lleva el ticker dentro («AAPL INC», «NVDA
        // CORPORATION»), el title-case tampoco lo rompe: se restaura.
        const symbol = stock.symbol.trim().toUpperCase();
        const name = stock.name.trim().toUpperCase() === symbol
            ? symbol
            : restoreTickerCaseInName(formatCompanyName(stock.name, locale), symbol);
        const priority = priorityLabel(stock.symbol);
        return (
            <>
            <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                    <span className="font-mono text-base font-semibold leading-5 text-ink-heading tabular-nums">{symbol}</span>{' '}
                    {stock.exchange ? <span className="text-xs font-medium text-foreground">{stock.exchange}</span> : null}{' '}
                    {priority ? <span className="ml-auto text-xs font-medium text-accent-ink">{priority}</span> : null}
                </div>
                <div className="mt-1 flex flex-wrap items-baseline gap-x-2">
                    <span className="search-item-name line-clamp-2 break-words" title={name}>{name}</span>{' '}
                    {stock.type ? <span className="text-xs text-muted-foreground">{etiquetaTipoInstrumento(stock.type, locale, t)}</span> : null}
                </div>
                {stock.fichaCoverage === 'unknown' ? (
                    <div className="mt-0.5 text-xs text-overlay-warning-ink">{t('ui.command.unverifiedCoverage')}</div>
                ) : null}
            </div>
            {/* Marcas sin salir de la paleta: mousedown detenido para que
                el gesto no navegue a la ficha (la fila navega en
                mousedown, ver goOnce); el clic solo marca/desmarca. */}
            <span className="flex shrink-0 items-center gap-0.5">
                <button
                    type="button"
                    aria-pressed={isFavorite}
                    aria-label={t(isFavorite ? 'ui.command.removeFavorite' : 'ui.command.addFavorite', { symbol: stock.symbol })}
                    onMouseDown={(event) => { event.preventDefault(); event.stopPropagation(); }}
                    onClick={(event) => { event.stopPropagation(); toggleFavorite(stock); }}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-surface-2 hover:text-foreground"
                >
                    <Star aria-hidden="true" className={`h-4 w-4 ${isFavorite ? 'fill-foreground text-foreground' : ''}`} />
                </button>
                <button
                    type="button"
                    aria-pressed={inCompare}
                    aria-label={t(inCompare ? 'ui.command.removeCompare' : 'ui.command.addCompare', { symbol: stock.symbol })}
                    onMouseDown={(event) => { event.preventDefault(); event.stopPropagation(); }}
                    onClick={(event) => { event.stopPropagation(); toggleCompare(stock); }}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-surface-2 hover:text-accent-ink"
                >
                    <Scale aria-hidden="true" className={`h-4 w-4 ${inCompare ? 'text-accent-ink' : ''}`} />
                </button>
            </span>
        </>
        );
    };

    // Una sola acción de ticker directo, incluido cuando falla el proveedor.
    const directSymbolItem = directSymbol ? (
        <CommandItem
            value={`direct:${directSymbol}`}
            onSelect={() => handleSelectStock(directSymbol)}
            onMouseDown={(event) => handleMouseDownStock(event, directSymbol)}
            onMouseEnter={() => handlePrefetchStock(directSymbol)}
            className="search-item-link min-h-11 w-full text-left"
        >
            <TrendingUp aria-hidden="true" className="h-4 w-4 text-nav-active" />
            <div className="min-w-0 flex-1">
                <div className="search-item-name [overflow-wrap:anywhere]">{t('ui.command.openSymbol', { symbol: directSymbol })}</div>
                <div className="text-sm text-muted-foreground">{t('ui.command.directSymbol')}</div>
            </div>
            <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
        </CommandItem>
    ) : null;

    const routesFirst = Boolean(exactNavItem) && !exactCommand;
    const routeGroups = (
        <>
        {visibleRoutes.map(({ section, sectionTitle, items }) => (
                        <CommandGroup
                            key={sectionTitle || section.items[0]?.href}
                            heading={sectionTitle}
                            className="[&_[cmdk-group-heading]]:px-4 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wide [&_[cmdk-group-heading]]:text-muted-foreground"
                        >
                            {items.map(({ item, label, haystacks }) => (
                                <CommandItem
                                    key={item.href}
                                    value={`ir:${item.href}`}
                                    keywords={haystacks.filter(Boolean)}
                                    onSelect={() => goOnce(item.href)}
                                    onMouseDown={(event) => handleMouseDownNavigate(event, item.href)}
                                    onMouseEnter={() => router.prefetch(item.href)}
                                    className="flex min-h-11 items-center gap-2 px-4"
                                >
                                    {item.icon && <item.icon aria-hidden="true" className="h-4 w-4 text-muted-foreground" />}
                                    <span className="flex-1 truncate">{label}</span>
                                    <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                                </CommandItem>
                            ))}
                        </CommandGroup>
                    ))}
        </>
    );

    // Selección por defecto (Enter): comando exacto > sección exacta >
    // favorito/reciente > primera empresa > símbolo directo > comando
    // parcial > comparador > primera ruta. Sin empresas ni directo, Enter
    // caía en la fila de Biblioteca (primera en el DOM) aunque hubiera una
    // ruta que casaba con lo tecleado.
    return (
            <CommandDialog
                open={open}
                commandProps={{shouldFilter:false, label:t('ui.command.inputAria'), value:selectedValue || (exactCommand ? `cmd:${exactCommand.command.code}` : exactNavItem ? `ir:${exactNavItem.item.href}` : !isSearchMode && favoriteStocks[0] ? `stock:${favoriteStocks[0].symbol}` : !isSearchMode && recentStocks[0] ? `stock:${recentStocks[0].symbol}` : displayStocks[0] ? `stock:${displayStocks[0].symbol}` : directSymbol ? `direct:${directSymbol}` : partialCommands[0] ? `cmd:${partialCommands[0].cmd.code}` : !isSearchMode && compare.length > 0 ? 'compare:open' : visibleRoutes[0]?.items[0] ? `ir:${visibleRoutes[0].items[0].item.href}` : undefined), onValueChange:setSelectedValue}}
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
                <div className={searchTerm ? "search-field pr-28" : "search-field"}>
                    {!searchTerm ? (
                        <span aria-hidden="true" className="pointer-events-none absolute left-11 right-16 top-1/2 -translate-y-1/2 truncate text-base text-muted-foreground sm:hidden">
                            {t('ui.search.stocksPlaceholder')}
                        </span>
                    ) : null}
                    <CommandInput
                        value={searchTerm}
                        onValueChange={(value) => {
                            setSearchTerm(value);
                            abortControllerRef.current?.abort();
                            setSearchError(false);
                            setSettledQuery("");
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
                                // Igual que cmdk: Intro puede confirmar texto, no el destino.
                                if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
                                event.preventDefault();
                                event.stopPropagation();
                                goOnce(exactCommand.command.href(exactCommand.ticker));
                            }
                        }}
                        autoCapitalize="none"
                        autoComplete="off"
                        autoCorrect="off"
                        spellCheck={false}
                        enterKeyHint="search"
                        placeholder={t('ui.command.inputPlaceholder')}
                        aria-label={t('ui.command.inputAria')}
                        className="search-input"
                    />
                    {searchTerm ? (
                        <button
                            type="button"
                            aria-label={t('ui.command.clearSearch')}
                            onMouseDown={(event) => event.preventDefault()}
                            onClick={(event) => {
                                // Mismo reset que vaciar a mano: sin consulta
                                // ni resultados de la anterior, y el foco de
                                // vuelta al campo para seguir escribiendo sin
                                // otro toque (en móvil, borrar letra a letra
                                // con el teclado abierto es el gesto lento).
                                abortControllerRef.current?.abort();
                                setSearchTerm("");
                                setStocks([]);
                                setSearchError(false);
                                setSettledQuery("");
                                setSelectedValue("");
                                setLoading(false);
                                event.currentTarget.closest('[role="dialog"]')
                                    ?.querySelector<HTMLInputElement>('input')?.focus();
                            }}
                            className="absolute right-12 top-1/2 inline-flex size-11 -translate-y-1/2 items-center justify-center rounded-lg text-foreground transition-colors hover:bg-surface-2 hover:text-ink-heading"
                        >
                            <X aria-hidden="true" className="h-5 w-5" />
                        </button>
                    ) : null}
                    {loading && <Loader2 aria-hidden="true" className={searchTerm ? "search-loader right-24" : "search-loader"} />}
                </div>
                <CommandList label={t('ui.command.title')} className="search-list" style={listMaxHeight ? { maxHeight: listMaxHeight } : undefined}>
                    {/* El comando exacto NO depende del proveedor de busqueda:
                        se muestra aunque Finnhub este cargando o haya fallado,
                        porque es una ruta local de la app. */}
                    {exactCommand ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={t('search.command.heading')}>
                                    <CommandItem
                                        key={exactCommand.command.code}
                                        value={`cmd:${exactCommand.command.code}`}
                                        onSelect={() => goOnce(exactCommand.command.href(exactCommand.ticker))}
                                        onMouseDown={(event) => handleMouseDownNavigate(event, exactCommand.command.href(exactCommand.ticker))}
                                        onMouseEnter={() => router.prefetch(exactCommand.command.href(exactCommand.ticker).split('#')[0])}
                                        className="search-item-link min-h-11 w-full text-left"
                                    >
                                        <Terminal aria-hidden="true" className="h-4 w-4 text-nav-active" />
                                        <div className="min-w-0 flex-1">
                                            <div className="search-item-name truncate font-mono">{exactCommand.ticker} {exactCommand.command.code}</div>
                                            <div className="text-sm text-muted-foreground">{t(exactCommand.command.labelKey)}</div>
                                        </div>
                                        <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                                    </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {providerLoading && displayStocks.length === 0 ? (
                        <div role="status" className="search-list-indicator">{t('ui.command.loading')}</div>
                    ) : null}
                    {providerError ? (
                        <div role="alert" className="search-list-indicator">{t('ui.command.error')}</div>
                    ) : null}
                    {/* «Sin resultados» explícito aunque quede la fila de
                        biblioteca debajo: buscar zzzqqq no decía nada y
                        Enter abría una ficha inexistente (pestaña persistente). */}
                    {!providerLoading && !providerError && displayStocks.length === 0 && partialCommands.length === 0 && !exactCommand
                        && (!isSearchMode ? recentStocks.length === 0 && favoriteStocks.length === 0 && compare.length === 0 : visibleRoutes.length === 0) ? (
                        <div role="status" className="search-list-indicator">
                            {isSearchMode ? t('ui.search.noResults') : t('ui.command.noStocks')}
                        </div>
                    ) : null}
                    {!isSearchMode && favoriteStocks.length > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={t('ui.command.favoriteGroup')}>
                            {favoriteStocks.map(stock => (
                                <CommandItem
                                    key={`favorite:${stock.symbol}`}
                                    value={`stock:${stock.symbol}`}
                                    onSelect={() => handleSelectStock(stock.symbol, stock)}
                                    onMouseDown={(event) => handleMouseDownStock(event, stock.symbol, stock)}
                                    onMouseEnter={() => handlePrefetchStock(stock.symbol)}
                                    className="search-item-link min-h-11 w-full text-left"
                                >
                                    {stockSummary(stock)}
                                </CommandItem>
                            ))}
                        </CommandGroup>
                    ) : null}
                    {!isSearchMode && compare.length > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={t('ui.command.compareGroup', { n: compare.length })}>
                            <CommandItem
                                value="compare:open"
                                onSelect={() => goOnce(`/comparador?symbols=${encodeURIComponent(compare.map((row) => row.symbol).join(','))}`)}
                                onMouseDown={(event) => handleMouseDownNavigate(event, `/comparador?symbols=${encodeURIComponent(compare.map((row) => row.symbol).join(','))}`)}
                                onMouseEnter={() => router.prefetch('/comparador')}
                                className="search-item-link min-h-11 w-full text-left"
                            >
                                <Scale aria-hidden="true" className="h-4 w-4 text-nav-active" />
                                <div className="min-w-0 flex-1">
                                    <div className="search-item-name truncate">{t('ui.command.openCompare')}: {compare.map((row) => row.symbol).join(' · ')}</div>
                                    <div className="text-sm text-muted-foreground">{t('ui.command.compareHint')}</div>
                                </div>
                                <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                            </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {!isSearchMode && recentStocks.length > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={t('ui.command.recentGroup')}>
                            {recentStocks.map(stock => (
                                <CommandItem
                                    key={`recent:${stock.symbol}`}
                                    value={`stock:${stock.symbol}`}
                                    onSelect={() => handleSelectStock(stock.symbol, stock)}
                                    onMouseDown={(event) => handleMouseDownStock(event, stock.symbol, stock)}
                                    onMouseEnter={() => handlePrefetchStock(stock.symbol)}
                                    className="search-item-link min-h-11 w-full text-left"
                                >
                                    {stockSummary(stock)}
                                </CommandItem>
                            ))}
                            <CommandItem
                                value="recents:clear"
                                onSelect={() => setRecents(clearRecentStocks())}
                                className="search-item-link min-h-11 w-full text-left text-foreground"
                            >
                                <span className="min-w-0 flex-1 truncate text-sm">{t('ui.command.clearRecents')}</span>
                            </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {routesFirst ? routeGroups : null}
                    {companyGroupCount > 0 ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={companyCount > 0 ? t('ui.command.companiesCount', { n: companyCount }) : undefined}>
                            {displayStocks.map(stock => (
                                <CommandItem
                                    key={stock.symbol}
                                    value={`stock:${stock.symbol}`}
                                    onSelect={() => handleSelectStock(stock.symbol, stock)}
                                    onMouseDown={(event) => handleMouseDownStock(event, stock.symbol, stock)}
                                    onMouseEnter={() => handlePrefetchStock(stock.symbol)}
                                    className="search-item-link min-h-11 w-full text-left"
                                >
                                    {stockSummary(stock)}
                                </CommandItem>
                            ))}
                            {partialCommands.map(({ cmd, ticker }) => (
                                <CommandItem
                                    key={cmd.code}
                                    value={`cmd:${cmd.code}`}
                                    onSelect={() => goOnce(cmd.href(ticker))}
                                    onMouseDown={(event) => handleMouseDownNavigate(event, cmd.href(ticker))}
                                    onMouseEnter={() => router.prefetch(cmd.href(ticker).split('#')[0])}
                                    className="search-item-link min-h-11 w-full text-left"
                                >
                                    <Terminal aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
                                    <div className="min-w-0 flex-1">
                                        <div className="search-item-name truncate font-mono">{ticker} {cmd.code}</div>
                                        <div className="text-sm text-muted-foreground">{t(cmd.labelKey)}</div>
                                    </div>
                                </CommandItem>
                            ))}
                            {directSymbolItem}
                        </CommandGroup>
                    ) : null}
                    {libraryHref ? (
                        <CommandGroup className="[&_[cmdk-group-heading]]:text-foreground" heading={t('ui.command.libraryGroup')}>
                            <CommandItem
                                value={`library:${trimmedSearch}`}
                                onSelect={() => goOnce(libraryHref)}
                                onMouseDown={(event) => handleMouseDownNavigate(event, libraryHref)}
                                onMouseEnter={() => router.prefetch(libraryHref)}
                                className="search-item-link min-h-11 w-full text-left"
                            >
                                <BookOpen aria-hidden="true" className="h-4 w-4 text-nav-active" />
                                <div className="min-w-0 flex-1">
                                    <div className="search-item-name truncate">{t('ui.command.librarySearch', { query: trimmedSearch })}</div>
                                    <div className="text-sm text-muted-foreground">{t('ui.command.librarySearchHint')}</div>
                                </div>
                                <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5 text-muted-foreground" />
                            </CommandItem>
                        </CommandGroup>
                    ) : null}
                    {!routesFirst ? routeGroups : null}
                </CommandList>
            </CommandDialog>

    )
}

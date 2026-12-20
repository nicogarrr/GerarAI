'use client';

import { createLatestRequestGate } from '@/lib/latest-request';
import { computeListFit, computeSpaceBelow, inputAboveViewport } from './list-fit';
import { withFetchDeadline } from '@/lib/upstream/fetch-deadline';
import { useCallback, useEffect, useId, useImperativeHandle, useRef, useState, type Ref } from 'react';
import dynamic from 'next/dynamic';
import { Loader2 } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { searchStocksWithStatus, type SearchStocksResult } from '@/lib/actions/finnhub.actions';

// El desplegable (Popover: floating-ui, colisiones, portal) viaja en chunk
// diferido y se monta en la primera apertura; el input queda eager y el
// chunk ancla el desplegable al div ya montado (sin remontarlo ni perder el
// foco). Precarga en focus: la búsqueda lleva debounce de 300 ms + red, así
// que el chunk llega antes que las sugerencias.
const loadResultsPopover = () => import('./TickerSearchResultsPopover');
const TickerSearchResultsPopover = dynamic(loadResultsPopover, { loading: () => null });

interface TickerSearchInputProps {
    /** Texto del input (controlado por el consumidor, que aplica su propio
     *  formato, p. ej. mayúsculas). */
    options?: Array<{symbol: string; name: string}>;
    disabled?: boolean;
    disabledSymbols?: string[];
    value?: string;
    defaultValue?: string;
    name?: string;
    required?: boolean;
    onValueChange?: (value: string) => void;
    /** Selección de una sugerencia: el consumidor decide qué hacer (navegar,
     *  rellenar un campo de formulario...). */
    onSelect?: (stock: StockWithWatchlistStatus) => void;
    /** Para formularios que confirman con un botón externo. Reutiliza la
     *  sugerencia activa de Intro, incluso si al pulsar se cerró la lista. */
    submitRef?: Ref<() => void>;
    /** Enter con la búsqueda ya resuelta y sin sugerencias (sin resultados o
     *  proveedor caído): el consumidor decide qué hacer con el texto (p. ej.
     *  la watchlist lo añade por su símbolo). Sin la prop, Enter no hace nada. */
    onEnterWithoutResults?: (text: string) => void;
    placeholder?: string;
    id?: string;
    /** Error de validación del formulario que lo aloja: marca el campo y lo enlaza con el mensaje. */
    invalid?: boolean;
    describedBy?: string;
    className?: string;
    maxLength?: number;
    ariaLabel?: string;
    onBlur?: () => void;
    /** Valor ya seleccionado al montar (p. ej. alta con acción predefinida
     *  desde la watchlist): evita disparar una búsqueda inicial con el
     *  valor prefijado; al editar el input la búsqueda funciona igual. */
    initialSelectedValue?: string;
    /** Dirección fija del desplegable. Con 'bottom' la lista abre SIEMPRE
     *  hacia abajo (Nico, 21-oct-2026: la vio abrirse hacia arriba con el
     *  teclado del iPhone) y su altura se mide contra el espacio real bajo
     *  el input en el visual viewport (geometría pura en ./list-fit): no
     *  supera ese espacio (suelo 0, sin mínimos mágicos) y, si el hueco es
     *  incómodo, se crea espacio desplazando la página una única vez por
     *  apertura. Re-medición viva con los eventos del visualViewport.
     *  Sin la prop: comportamiento automático de Radix (colisiones y
     *  volteo) como antes. */
    dropdownSide?: 'bottom';
}

/** Buscador de ticker/nombre con autocompletado inline, compartido en la
 *  app (Nico, 20-oct-2026: Form 4 no sugería «AMZN» al escribir «AMZ»).
 *  Reutiliza la búsqueda del buscador global (searchStocksWithStatus) y el
 *  dropdown probado del alta en cartera, con el gate de petición más reciente
 *  (F215), debounce de 300 ms y deadline de 6 s (patrón de la watchlist).
 *  El dropdown usa el Popover existente con portal y colisiones: se superpone
 *  al contenido sin quedar recortado por el scroll de un diálogo. */
import { useT } from '@/lib/i18n/client';

export function TickerSearchInput({ value: controlledValue, defaultValue = '', name, required, options, disabled = false, disabledSymbols = [], onValueChange, onSelect, onEnterWithoutResults, submitRef, onBlur, placeholder, id, className = 'h-11 w-full bg-gray-900 text-base text-gray-100', maxLength, ariaLabel, dropdownSide, initialSelectedValue, invalid, describedBy }: TickerSearchInputProps) {
    const ti = useT();
    const resolvedPlaceholder = placeholder ?? ti('search.tickerPlaceholder');
    const [localValue, setLocalValue] = useState(defaultValue);
    const value = controlledValue ?? localValue;
    const update = (next: string) => { setLocalValue(next); onValueChange?.(next); };
    const listId = useId();
    const selected = useRef<string | null>(initialSelectedValue ?? null);
    const focused = useRef(false);
    const root = useRef<HTMLDivElement>(null);
    const [active, setActive] = useState(-1);
    const [results, setResults] = useState<StockWithWatchlistStatus[]>([]);
    const [open, setOpen] = useState(false);
    // Una vez mostrado, el desplegable queda montado (cerrado) para que las
    // aperturas siguientes sean instantáneas.
    const [popoverMounted, setPopoverMounted] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(false);
    const searchGateRef = useRef(createLatestRequestGate());
    const searchTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    // Altura medida contra el visual viewport (solo con dropdownSide):
    // geometría pura de ./list-fit. La altura NO supera el espacio real
    // (suelo 0); si el hueco es incómodo se crea espacio con UN único
    // scroll por apertura (guardia scrolledForSpace, sin saltos repetidos).
    const [listMaxHeight, setListMaxHeight] = useState<number | null>(null);
    const scrolledForSpace = useRef(false);
    const measureBelowInput = useCallback(() => {
        if (!root.current || typeof window === 'undefined') return;
        const vv = window.visualViewport;
        const rect = root.current.getBoundingClientRect();
        // Cierre limpio: con la lista abierta y dirección forzada hacia
        // abajo, si el scroll de página deja el input por encima del
        // pliegue la lista flotaría fuera de la pantalla (QA 21-oct-2026).
        // No afecta al teclado: solo mira el borde SUPERIOR del viewport.
        if (inputAboveViewport(rect.bottom, vv ? vv.offsetTop : 0)) {
            setOpen(false);
            return;
        }
        const spaceBelow = computeSpaceBelow(rect.bottom, vv ? vv.height : window.innerHeight, vv ? vv.offsetTop : 0);
        const fit = computeListFit(spaceBelow, scrolledForSpace.current);
        if (fit.shouldScroll) {
            scrolledForSpace.current = true;
            root.current.scrollIntoView({ block: 'center' });
            // El listener de resize/scroll del visualViewport re-medirá.
        }
        setListMaxHeight(fit.maxHeight);
    }, []);

    // Con la lista abierta y dirección forzada, re-medir cuando cambia el
    // visual viewport (teclado que abre/cierra, offset por barras, scroll).
    // Al cerrar, la guardia de scroll se resetea para la próxima apertura.
    useEffect(() => {
        if (!dropdownSide || typeof window === 'undefined') return;
        if (!open) {
            scrolledForSpace.current = false;
            return;
        }
        measureBelowInput();
        const vv = window.visualViewport;
        vv?.addEventListener('resize', measureBelowInput);
        vv?.addEventListener('scroll', measureBelowInput);
        window.addEventListener('resize', measureBelowInput);
        // El scroll de PÁGINA no siempre dispara 'scroll' del visualViewport
        // (Chromium: no; el ancla puede salir del pliegue sin evento vv):
        // hace falta el scroll de ventana, en capture para cubrir también
        // contenedores con scroll propio.
        window.addEventListener('scroll', measureBelowInput, true);
        return () => {
            vv?.removeEventListener('resize', measureBelowInput);
            vv?.removeEventListener('scroll', measureBelowInput);
            window.removeEventListener('resize', measureBelowInput);
            window.removeEventListener('scroll', measureBelowInput, true);
        };
    }, [dropdownSide, open, measureBelowInput]);

    // Última query cuya búsqueda terminó (con o sin sugerencias): Enter sin
    // resultados solo actúa sobre una búsqueda resuelta, nunca en vuelo.
    const settledQueryRef = useRef<string | null>(null);
    const pending = useRef<{ query: string; result: Promise<SearchStocksResult> } | null>(null);
    const runSearch = useCallback(async (query: string, commit?: (stocks: StockWithWatchlistStatus[]) => void) => {
        const ticket = searchGateRef.current.begin();
        setLoading(true);
        setError(false);
        try {
            // Pasar al botón pierde el foco e invalida el pintado anterior.
            // Reutilizar su petición no abre dos consultas por el mismo gesto.
            const request: Promise<SearchStocksResult> = commit && pending.current?.query === query
                ? pending.current.result
                : options
                    ? Promise.resolve({ status: 'ok', stocks: options.filter(stock => `${stock.symbol} ${stock.name}`.toLowerCase().includes(query.toLowerCase())).map(stock => ({...stock, exchange: '', type: '', isInWatchlist: false})) })
                    : withFetchDeadline(() => searchStocksWithStatus(query), 6000);
            if (submitRef) pending.current = { query, result: request };
            const result = await request;
            if (!searchGateRef.current.isLatest(ticket)) return;
            settledQueryRef.current = query;
            if (result.status === 'error') {
                // Fallo del proveedor: no fingir "sin resultados" (F215).
                setError(true);
                setResults([]);
                setOpen(false);
            } else if (commit) {
                setOpen(false);
                commit(result.stocks.slice(0, 8));
            } else {
                setError(false);
                setResults(result.stocks.slice(0, 8));
                if (dropdownSide) measureBelowInput();
                setOpen(focused.current);
                setActive(-1);
            }
        } catch {
            if (!searchGateRef.current.isLatest(ticket)) return;
            setError(true);
            setResults([]);
            setOpen(false);
        } finally {
            if (searchGateRef.current.isLatest(ticket)) {
                pending.current = null;
                setLoading(false);
            }
        }
    }, [options, dropdownSide, measureBelowInput, submitRef]);

    useEffect(() => {
        // La query cambió: invalida YA cualquier búsqueda en vuelo. No esperar
        // al debounce: una respuesta tardía de la query anterior no puede
        // pintar resultados ni errores sobre la nueva (ni repintar tras borrar).
        const gate = searchGateRef.current;
        gate.invalidate();
        if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current);
        const query = value.trim();
        if (query.length >= 1 && selected.current !== value && focused.current) {
            searchTimeoutRef.current = setTimeout(() => {
                runSearch(query);
            }, 300);
        } else {
            setResults([]);
            setOpen(false);
            setError(false);
            setLoading(false);
        }
        return () => {
            if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current);
            gate.invalidate();
        };
    }, [value, runSearch]);

    // Elegible = no deshabilitado y aún no seguido: misma regla para Intro,
    // flechas, clic y la confirmación externa (submitRef).
    const canChoose = (stock: StockWithWatchlistStatus) => !disabled && !disabledSymbols.includes(stock.symbol.toUpperCase());
    const choose = (stock: StockWithWatchlistStatus) => {
        if (!canChoose(stock)) return;
        setOpen(false);
        setResults([]);
        searchGateRef.current.invalidate();
        if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current);
        selected.current = stock.symbol;
        update(stock.symbol);
        setLoading(false);
        onSelect?.(stock);
    };

    const trimmed = value.trim();
    // Activa ELEGIBLE derivada, única para campo y lista: si la fila activa
    // deja de ser elegible con la lista abierta (p. ej. cambian los símbolos
    // seguidos), ni el campo la anuncia ni la lista la resalta/selecciona.
    const activeStock = active >= 0 && active < results.length ? results[active] : undefined;
    const activeChoice = activeStock && canChoose(activeStock) ? active : -1;
    const submitChoice = () => {
        if (disabled) return;
        if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current);
        // Si la primera sugerencia ya se sigue, Intro elige la primera
        // elegible; si TODAS están seguidas no se elige nada ni se invoca el
        // alta manual (esa solo existe sin resultados).
        const commit = (stocks: StockWithWatchlistStatus[], preferred?: StockWithWatchlistStatus) => {
            const stock = preferred && canChoose(preferred) ? preferred : stocks.find(canChoose);
            if (stock) choose(stock);
            else if (stocks.length === 0) onEnterWithoutResults?.(trimmed);
        };
        if (!trimmed || selected.current === value) return commit([]);
        if (!error && !loading && settledQueryRef.current === trimmed) {
            return commit(results, active >= 0 ? results[active] : undefined);
        }
        void runSearch(trimmed, commit);
    };
    useImperativeHandle(submitRef, () => submitChoice);
    const showPopover = open && results.length > 0;
    if (showPopover && !popoverMounted) setPopoverMounted(true);
    return (
        <><div ref={root} className="relative min-w-0 flex-1" onBlur={(event) => {
            if (event.relatedTarget instanceof Node && root.current?.contains(event.relatedTarget)) return;
            onBlur?.();
            focused.current = false;
            searchGateRef.current.invalidate();
            if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current);
            setOpen(false);
            setLoading(false);
        }}>
            <Input
                id={id}
                aria-invalid={invalid || undefined}
                aria-describedby={invalid ? describedBy : undefined}
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                value={value}
                disabled={disabled}
                name={name}
                required={required}
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={showPopover}
                aria-controls={showPopover ? listId : undefined}
                aria-activedescendant={showPopover && activeChoice >= 0 ? `${listId}-${activeChoice}` : undefined}
                onFocus={() => {
                focused.current = true;
                void loadResultsPopover();
                if (dropdownSide) {
                    // Medición inicial; el ajuste de scroll lo decide la
                    // geometría (una única vez por apertura).
                    measureBelowInput();
                }
                if (value.trim() && selected.current !== value) void runSearch(value.trim());
            }}
                onChange={(event) => {
                    searchGateRef.current.invalidate();
                    pending.current = null;
                    settledQueryRef.current = null;
                    selected.current = null;
                    setResults([]); setOpen(false); setActive(-1); setError(false); setLoading(false);
                    update(event.target.value);
                }}
                onKeyDown={(event) => {
                    // La composición (IME) decide sus flechas, Intro y Escape.
                    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
                    if (submitRef && event.key === 'Enter') {
                        event.preventDefault();
                        submitChoice();
                        return;
                    }
                    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); searchGateRef.current.invalidate(); if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current); setOpen(false); setLoading(false); }
                    if (event.key === 'Enter' && onEnterWithoutResults && !results.length && !loading
                        && settledQueryRef.current === event.currentTarget.value.trim()) {
                        event.preventDefault();
                        onEnterWithoutResults(event.currentTarget.value.trim());
                        return;
                    }
                    const arrowKey = event.key === 'ArrowDown' || event.key === 'ArrowUp';
                    if (!results.length || (!open && (!arrowKey || loading || settledQueryRef.current !== trimmed))) return;
                    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                        event.preventDefault();
                        // Saltar las filas ya seguidas sin sacar el foco del
                        // campo; si ninguna es elegible, la activa no se mueve.
                        const dir = event.key === 'ArrowDown' ? 1 : -1;
                        if (!open) setOpen(true);
                        let next = dir === 1 ? (open ? (active + 1) % results.length : 0) : (!open || active <= 0 ? results.length - 1 : active - 1);
                        for (let step = 0; step < results.length && !canChoose(results[next]); step += 1) {
                            next = (next + dir + results.length) % results.length;
                        }
                        if (canChoose(results[next])) {
                            setActive(next);
                            document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' });
                        }
                    }
                    if (event.key === 'Enter') {
                        event.preventDefault();
                        const stock = activeChoice >= 0 ? results[activeChoice] : results.find(canChoose);
                        if (stock) choose(stock);
                    }
                }}
                placeholder={resolvedPlaceholder}
                maxLength={maxLength}
                aria-label={ariaLabel ?? resolvedPlaceholder}
                autoComplete="off"
                className={`${className} min-h-11 text-base`}
            />
            {loading ? (
                <Loader2 aria-hidden="true" className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-gray-500" />
            ) : null}
            {error ? (
                <p role="alert" className="mt-1 text-xs text-red-400">
                    {ti('search.providerError')}
                </p>
            ) : null}
            {open && !loading && !error && results.length === 0 && trimmed ? (
                <p role="status" aria-live="polite" className="mt-1 text-sm text-gray-500">{ti('search.noResultsFor', { query: trimmed })}</p>
            ) : null}
            </div>
            {popoverMounted ? (
                <TickerSearchResultsPopover
                    anchorRef={root}
                    open={showPopover}
                    onOpenChange={setOpen}
                    dropdownSide={dropdownSide}
                    listMaxHeight={listMaxHeight}
                    listId={listId}
                    results={results}
                    active={activeChoice}
                    disabled={disabled}
                    disabledSymbols={disabledSymbols}
                    onChoose={choose}
                />
            ) : null}
        </>
    );
}

'use client';

/**
 * Barra de pestañas de acciones abiertas y listas con nombre.
 *
 * El layout decide si la barra está habilitada en el servidor. El modelo
 * puro vive en lib/pestanas-acciones-listas; aquí solo se pinta y se
 * persiste en el navegador, con clave por cuenta para no mezclar usuarios
 * en un equipo compartido. La explicación va tras la viñeta (i).
 */

import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useParams, usePathname } from 'next/navigation';
import { ListPlus, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { InfoTip } from '@/components/ui/info-tip';
import { useT } from '@/lib/i18n/client';
import {
    MAX_PESTANAS,
    MAX_TICKERS_POR_LISTA,
    anadirTicker,
    crearPestana,
    deserializarPestanas,
    eliminarPestana,
    normalizarTicker,
    quitarTicker,
    serializarPestanas,
    type Pestana,
} from '@/lib/pestanas-acciones-listas';

function storageKey(userId: string): string {
    return `gerarai:pestanas:${userId}:v1`;
}

function newId(): string {
    try {
        return crypto.randomUUID();
    } catch {
        return `p-${Date.now()}-${Math.floor(Math.random() * 1e9)}`;
    }
}

// Al cerrar una ficha o quitar un símbolo, el botón desaparece. Dejar
// el teclado en el siguiente elemento de la misma fila, nunca en el body.
function focusNeighbour(button: HTMLButtonElement, fallback: HTMLButtonElement | null) {
    const chip = button.parentElement;
    const adjacent = chip?.nextElementSibling ?? chip?.previousElementSibling;
    (adjacent?.querySelector<HTMLElement>('a, button') ?? fallback)?.focus();
}

const subscribeHydration = () => () => {};

export default function OpenStockTabs({ userId }: { userId: string }) {
    // Solo el navegador conoce las listas. Reservar la fila durante la
    // hidratación evita que el título salte al cargar el almacenamiento.
    const hydrated = useSyncExternalStore(subscribeHydration, () => true, () => false);
    if (!hydrated) return <div aria-hidden="true" className="mb-1 h-11" />;

    // No reutilizar el borrador ni persistir la selección de otra cuenta
    // durante el render intermedio del cambio de usuario.
    return <AccountTabs key={userId} userId={userId} />;
}

function AccountTabs({ userId }: { userId: string }) {
    const ti = useT();
    const pathname = usePathname();
    const { ticker } = useParams<{ ticker?: string }>();
    // /research/news, /research/sources y demás destinos fijos no son símbolos.
    // Es el segmento dinámico [ticker], no la forma de la URL, quien decide.
    const currentTicker = pathname?.startsWith('/research/') && typeof ticker === 'string'
        ? normalizarTicker(ticker) : null;
    const newListButton = useRef<HTMLButtonElement>(null);
    const openListButton = useRef<HTMLButtonElement>(null);
    const nameInput = useRef<HTMLInputElement>(null);
    const strip = useRef<HTMLDivElement>(null);
    const panelId = useId();
    const formId = useId();
    const [tabs, setTabs] = useState<Pestana[]>(() => {
        try {
            return deserializarPestanas(window.localStorage.getItem(storageKey(userId)));
        } catch {
            return [];
        }
    });
    const [previousTicker, setPreviousTicker] = useState<string | null>(null);
    const [openListId, setOpenListId] = useState<string | null>(null);
    const [showForm, setShowForm] = useState(false);
    const [listName, setListName] = useState('');
    const [listTickers, setListTickers] = useState('');
    const [error, setError] = useState<string | null>(null);

    // Solo al entrar en otra ficha. Si se cierra la pestaña actual no
    // debe reaparecer por abrir el formulario o editar una lista.
    if (previousTicker !== currentTicker) {
        setPreviousTicker(currentTicker);
        if (currentTicker && !tabs.some(tab => tab.tipo === 'accion' && tab.tickers[0] === currentTicker)) {
            setTabs(crearPestana(tabs, {
                id: `accion:${currentTicker}`, tipo: 'accion', titulo: currentTicker, tickers: [currentTicker],
            }));
        }
    }

    useEffect(() => {
        try {
            window.localStorage.setItem(storageKey(userId), serializarPestanas(tabs));
        } catch {
            // Almacenamiento lleno o bloqueado: las pestañas son una ayuda,
            // nunca un motivo para romper la navegación.
        }
    }, [tabs, userId]);

    const activeId = tabs.find(tab => tab.tipo === 'accion' && tab.tickers[0] === currentTicker)?.id;
    useEffect(() => {
        // Mover solo la tira: abrir una ficha por un enlace profundo no
        // debe devolver el documento al principio.
        const row = strip.current;
        const chip = row?.querySelector('[aria-current="page"]')?.parentElement;
        if (!row || !chip) return;
        const bounds = row.getBoundingClientRect();
        const item = chip.getBoundingClientRect();
        if (item.right > bounds.right) row.scrollLeft += item.right - bounds.right;
        else if (item.left < bounds.left) row.scrollLeft += item.left - bounds.left;
    }, [activeId]);

    useEffect(() => {
        if (showForm) nameInput.current?.focus();
    }, [showForm]);

    useEffect(() => {
        if (openListId) openListButton.current?.focus();
    }, [openListId]);

    // El modelo limita los datos al guardarlos. Contar antes para no
    // recortar el borrador en silencio ni penalizar símbolos repetidos.
    const entered = listTickers.split(',').map((part) => part.trim()).filter(Boolean);
    const tickers = entered.length ? entered : currentTicker ? [currentTicker] : [];
    const count = new Set(tickers.map(normalizarTicker).filter(Boolean)).size;
    const tooMany = count > MAX_TICKERS_POR_LISTA;
    const tabsFull = tabs.length >= MAX_PESTANAS;
    const countId = `${formId}-count`;
    const limitId = `${formId}-limit`;
    const tabsLimitId = `${formId}-tabs-limit`;

    function createList() {
        if (tabsFull || tooMany) return;
        setError(null);
        const id = newId();
        const next = crearPestana(tabs, {
            id,
            tipo: 'lista',
            titulo: listName,
            tickers,
        });
        if (next === tabs) {
            setError(ti('watchlist.tabs.invalid'));
            return;
        }
        setTabs(next);
        setOpenListId(id);
        setListName('');
        setListTickers('');
        setShowForm(false);
    }

    const openList = tabs.find((tab) => tab.id === openListId && tab.tipo === 'lista') ?? null;
    const canOfferCurrent = currentTicker && openList && !openList.tickers.includes(currentTicker);
    const listFull = canOfferCurrent && openList.tickers.length >= MAX_TICKERS_POR_LISTA;

    return (
        <nav aria-label={ti('watchlist.tabs.openTabs')} className="mb-1 min-w-0">
            <div className="flex min-h-11 items-center gap-1">
                <span className="flex items-center text-sm font-medium text-gray-300 appearance-light:text-ink-emphasis xl:shrink-0">
                    <span className={tabs.length ? 'hidden xl:inline' : undefined}>
                        {ti('watchlist.tabs.title')}
                    </span>
                    <InfoTip label={ti('watchlist.tabs.title')}>
                        {tabs.length === 0 && <span className="mb-1 block font-medium">{ti('watchlist.tabs.empty')}</span>}
                        {ti('watchlist.tabs.info')}
                    </InfoTip>
                </span>
                {tabs.length > 0 && (
                    // Mantener los recuentos sr-only absolutos dentro de la
                    // tira: fuera del scroll ensanchan la página en móvil.
                    <div ref={strip} className="relative flex min-w-0 flex-wrap items-center gap-2.5">
                        {tabs.map((tab) => (
                            <span
                                key={tab.id}
                                className={`inline-flex max-w-full shrink-0 items-center rounded-lg text-sm ring-1 ring-inset ${
                                    tab.id === activeId
                                        ? 'bg-surface-2 text-teal-200 appearance-light:text-accent-ink ring-teal-500/60 appearance-light:ring-accent-border'
                                        : 'bg-surface-1 text-gray-200 appearance-light:text-ink-emphasis ring-gray-700 appearance-light:ring-border-strong'
                                }`}
                            >
                                {tab.tipo === 'accion' ? (
                                    <Link
                                        href={`/research/${encodeURIComponent(tab.tickers[0])}`}
                                        aria-current={tab.id === activeId ? 'page' : undefined}
                                        title={tab.titulo}
                                        className="inline-flex min-h-12 min-w-12 items-center justify-center rounded-md pl-3 pr-1 font-medium hover:text-teal-200 appearance-light:hover:text-accent-ink focus-visible:outline-offset-[-2px]"
                                    >
                                        <span className="truncate">{tab.titulo}</span>
                                    </Link>
                                ) : (
                                    <button
                                        ref={openListId === tab.id ? openListButton : null}
                                        type="button"
                                        aria-expanded={openListId === tab.id}
                                        aria-controls={openListId === tab.id ? panelId : undefined}
                                        title={tab.titulo}
                                        onClick={() => setOpenListId(openListId === tab.id ? null : tab.id)}
                                        className="inline-flex min-h-12 min-w-12 items-center gap-2 rounded-md pl-3 pr-1 font-medium hover:text-teal-200 appearance-light:hover:text-accent-ink focus-visible:outline-offset-[-2px] aria-expanded:text-teal-300 appearance-light:aria-expanded:text-accent-ink"
                                    >
                                        <span className="truncate">{tab.titulo}</span>
                                        <span aria-hidden="true" className="shrink-0 rounded-full bg-gray-700 appearance-light:bg-surface-2 px-1.5 text-xs tabular-nums text-gray-300 appearance-light:text-ink-emphasis">
                                            {tab.tickers.length}
                                        </span>
                                        <span className="sr-only">
                                            {tab.tickers.length === 1
                                                ? `1 ${ti('common.labels.ticker')}`
                                                : ti('watchlist.tabs.listCount', { count: tab.tickers.length })}
                                        </span>
                                    </button>
                                )}
                                <button
                                    type="button"
                                    aria-label={ti(
                                        tab.tipo === 'lista' ? 'watchlist.tabs.deleteList' : 'watchlist.tabs.closeTab',
                                        { title: tab.titulo },
                                    )}
                                    onClick={(event) => {
                                        focusNeighbour(event.currentTarget, newListButton.current);
                                        setTabs((previous) => eliminarPestana(previous, tab.id));
                                        if (openListId === tab.id) setOpenListId(null);
                                    }}
                                    className="inline-flex size-12 shrink-0 items-center justify-center rounded-md text-gray-300 appearance-light:text-ink-emphasis hover:text-gray-100 appearance-light:hover:text-ink-heading focus-visible:outline-offset-[-2px]"
                                >
                                    <X aria-hidden="true" className="size-5" />
                                </button>
                            </span>
                        ))}
                    </div>
                )}
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    ref={newListButton}
                    aria-expanded={showForm}
                    aria-controls={showForm ? formId : undefined}
                    title={ti('watchlist.tabs.newList')}
                    className="min-h-11 min-w-11 shrink-0 text-gray-300 appearance-light:text-ink-emphasis hover:text-teal-200 appearance-light:hover:text-accent-ink has-[>svg]:px-2"
                    onClick={() => {
                        setError(null);
                        setShowForm((value) => !value);
                    }}
                >
                    <ListPlus aria-hidden="true" className="size-4" />
                    <span className={tabs.length ? 'max-sm:sr-only' : undefined}>{ti('watchlist.tabs.newList')}</span>
                </Button>
            </div>

            {listFull && (
                <p id={`${panelId}-limit`} role="status" className="mt-1 text-sm text-gray-400 appearance-light:text-ink-secondary">
                    {ti('watchlist.tabs.fullList', { limit: MAX_TICKERS_POR_LISTA, ticker: currentTicker })}
                </p>
            )}
            {openList && (
                <div
                    id={panelId}
                    role="group"
                    aria-label={openList.titulo}
                    aria-describedby={listFull ? `${panelId}-limit` : undefined}
                    className="mt-1 flex min-w-0 items-center gap-1.5 rounded-lg border border-gray-700/60 appearance-light:border-border-strong bg-surface-1 p-1.5"
                >
                    {openList.tickers.length === 0 && !currentTicker && (
                        <p className="px-2 py-1 text-sm text-gray-400 appearance-light:text-ink-secondary">{ti('watchlist.tabs.empty')}</p>
                    )}
                    {canOfferCurrent && !listFull && (
                        <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            aria-label={ti('watchlist.tabs.addCurrent', { ticker: currentTicker })}
                            title={ti('watchlist.tabs.addCurrent', { ticker: currentTicker })}
                            className="min-h-11 min-w-11 max-w-[48%] shrink-0 text-teal-300 appearance-light:text-accent-ink hover:text-teal-200 appearance-light:hover:text-accent-ink"
                            onClick={() => {
                                openListButton.current?.focus();
                                setTabs((previous) => anadirTicker(previous, openList.id, currentTicker));
                            }}
                        >
                            <ListPlus className="size-4 sm:hidden" aria-hidden="true" />
                            <span className="truncate sm:hidden">{currentTicker}</span>
                            <span className="hidden truncate sm:inline">{ti('watchlist.tabs.addCurrent', { ticker: currentTicker })}</span>
                        </Button>
                    )}
                    <div className="flex min-w-0 flex-wrap items-center gap-2.5">
                        {openList.tickers.map((ticker) => (
                            <span
                                key={ticker}
                                className="inline-flex shrink-0 items-center rounded-md bg-surface-2 text-sm text-gray-200 appearance-light:text-ink-emphasis"
                            >
                                <Link
                                    href={`/research/${encodeURIComponent(ticker)}`}
                                    className="inline-flex min-h-12 min-w-12 items-center justify-center rounded-md pl-3 pr-1 font-medium hover:text-teal-200 appearance-light:hover:text-accent-ink focus-visible:outline-offset-[-2px]"
                                >
                                    {ticker}
                                </Link>
                                <button
                                    type="button"
                                    aria-label={`${ti('watchlist.tabs.closeTab', { title: ticker })} (${openList.titulo})`}
                                    onClick={(event) => {
                                        focusNeighbour(event.currentTarget, openListButton.current);
                                        setTabs((previous) => quitarTicker(previous, openList.id, ticker));
                                    }}
                                    className="inline-flex size-11 items-center justify-center rounded text-gray-400 appearance-light:text-ink-secondary hover:text-gray-100 appearance-light:hover:text-ink-heading focus-visible:outline-offset-[-2px]"
                                >
                                    <X aria-hidden="true" className="size-5" />
                                </button>
                            </span>
                        ))}
                    </div>
                </div>
            )}

            {showForm && (
                <form
                    id={formId}
                    aria-label={ti('watchlist.tabs.newList')}
                    onSubmit={(event) => {
                        event.preventDefault();
                        createList();
                    }}
                    onKeyDown={(event) => {
                        if (event.key !== 'Escape') return;
                        event.stopPropagation();
                        setShowForm(false);
                        newListButton.current?.focus();
                    }}
                    className="mt-2 grid gap-3 rounded-lg border border-gray-700/60 appearance-light:border-border-strong bg-surface-1 p-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end"
                >
                    <div>
                        <Label htmlFor="tabs-list-name" className="text-gray-300 appearance-light:text-ink-emphasis">
                            {ti('watchlist.tabs.listName')}
                        </Label>
                        <Input
                            ref={nameInput}
                            id="tabs-list-name"
                            value={listName}
                            aria-describedby={tabsFull ? tabsLimitId : undefined}
                            onChange={(event) => {
                                setError(null);
                                setListName(event.target.value);
                            }}
                            placeholder={ti('watchlist.tabs.listNamePlaceholder')}
                            className="mt-1.5 h-11 bg-surface-2 text-base text-gray-100 appearance-light:text-ink-heading sm:text-sm"
                        />
                    </div>
                    <div>
                        <div className="flex items-center justify-between gap-2">
                            <Label htmlFor="tabs-list-tickers" className="text-gray-300 appearance-light:text-ink-emphasis">
                                {ti('watchlist.tabs.listTickers')}
                            </Label>
                            <output
                                htmlFor="tabs-list-tickers"
                                className={`relative shrink-0 text-xs tabular-nums text-gray-400 appearance-light:text-ink-secondary`}
                            >
                                <span aria-hidden="true">{count}/{MAX_TICKERS_POR_LISTA}</span>
                                <span id={countId} className="sr-only">
                                    {ti('watchlist.tabs.tickerCount', { count, limit: MAX_TICKERS_POR_LISTA })}
                                </span>
                            </output>
                        </div>
                        <Input
                            id="tabs-list-tickers"
                            value={listTickers}
                            aria-invalid={tooMany || undefined}
                            aria-describedby={tooMany ? `${countId} ${limitId}` : countId}
                            onChange={(event) => {
                                setError(null);
                                setListTickers(event.target.value);
                            }}
                            placeholder={currentTicker ?? 'AAPL, MSFT'}
                            className="mt-1.5 h-11 bg-surface-2 text-base text-gray-100 appearance-light:text-ink-heading sm:text-sm"
                        />
                    </div>
                    <Button type="submit" disabled={tabsFull || tooMany} className="min-h-11">
                        {ti('watchlist.tabs.createList')}
                    </Button>
                    {tabsFull && (
                        <p id={tabsLimitId} role="status" className="text-sm text-gray-400 appearance-light:text-ink-secondary sm:col-span-3">
                            {ti('watchlist.tabs.tabLimit', { count: tabs.length, limit: MAX_PESTANAS })}
                        </p>
                    )}
                    {tooMany && (
                        <p id={limitId} role="status" className="text-sm text-gray-400 appearance-light:text-ink-secondary sm:col-span-3">
                            {ti('watchlist.tabs.tickerLimit', { limit: MAX_TICKERS_POR_LISTA })}
                        </p>
                    )}
                    {error && (
                        <p role="alert" className="text-sm text-red-300 appearance-light:text-feedback-error-ink sm:col-span-3">{error}</p>
                    )}
                </form>
            )}
        </nav>
    );
}

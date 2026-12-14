'use client';

/**
 * Barra de pestañas de acciones abiertas y listas con nombre.
 *
 * Solo se monta con NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS=1 (el layout
 * decide en el servidor; apagado por defecto no se pinta nada). El modelo
 * puro vive en lib/pestanas-acciones-listas; aquí solo se pinta y se
 * persiste en el navegador, con clave por cuenta para no mezclar usuarios
 * en un equipo compartido. La explicación va tras la viñeta (i).
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ListPlus, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { InfoTip } from '@/components/ui/info-tip';
import { useT } from '@/lib/i18n/client';
import {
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

function tickerFromPath(pathname: string | null): string | null {
    const match = /^\/research\/([^/]+)/.exec(pathname ?? '');
    if (!match) return null;
    try {
        return normalizarTicker(decodeURIComponent(match[1]));
    } catch {
        return null;
    }
}

export default function OpenStockTabs({ userId }: { userId: string }) {
    const ti = useT();
    const pathname = usePathname();
    const currentTicker = useMemo(() => tickerFromPath(pathname), [pathname]);
    const [tabs, setTabs] = useState<Pestana[]>([]);
    const [loaded, setLoaded] = useState(false);
    const [openListId, setOpenListId] = useState<string | null>(null);
    const [showForm, setShowForm] = useState(false);
    const [listName, setListName] = useState('');
    const [listTickers, setListTickers] = useState('');
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        try {
            setTabs(deserializarPestanas(window.localStorage.getItem(storageKey(userId))));
        } catch {
            setTabs([]);
        }
        setLoaded(true);
    }, [userId]);

    useEffect(() => {
        if (!loaded) return;
        try {
            window.localStorage.setItem(storageKey(userId), serializarPestanas(tabs));
        } catch {
            // Almacenamiento lleno o bloqueado: las pestañas son una ayuda,
            // nunca un motivo para romper la navegación.
        }
    }, [loaded, tabs, userId]);

    // La ficha abierta entra como pestaña (sin duplicar si ya estaba).
    useEffect(() => {
        if (!loaded || !currentTicker) return;
        setTabs((previous) =>
            previous.some((tab) => tab.tipo === 'accion' && tab.tickers[0] === currentTicker)
                ? previous
                : crearPestana(previous, {
                    id: `accion:${currentTicker}`,
                    tipo: 'accion',
                    titulo: currentTicker,
                    tickers: [currentTicker],
                }),
        );
    }, [loaded, currentTicker]);

    function createList() {
        setError(null);
        const tickers = listTickers.split(',').map((part) => part.trim()).filter(Boolean);
        const next = crearPestana(tabs, {
            id: newId(),
            tipo: 'lista',
            titulo: listName,
            tickers: tickers.length > 0 ? tickers : currentTicker ? [currentTicker] : [],
        });
        if (next === tabs) {
            setError(ti('watchlist.tabs.invalid'));
            return;
        }
        setTabs(next);
        setListName('');
        setListTickers('');
        setShowForm(false);
    }

    if (!loaded) return null;

    const openList = tabs.find((tab) => tab.id === openListId && tab.tipo === 'lista') ?? null;

    return (
        <nav aria-label={ti('watchlist.tabs.openTabs')} className="mb-4">
            <div className="flex flex-wrap items-center gap-1.5">
                <span className="flex items-center text-sm font-medium text-gray-300">
                    {ti('watchlist.tabs.title')}
                    <InfoTip label={ti('watchlist.tabs.title')}>
                        {ti('watchlist.tabs.info')}
                    </InfoTip>
                </span>
                {tabs.map((tab) => (
                    <span
                        key={tab.id}
                        className={`inline-flex min-h-9 items-center gap-1 rounded-lg border px-2 text-sm ${
                            tab.tipo === 'accion' && tab.tickers[0] === currentTicker
                                ? 'border-teal-500/60 bg-surface-2 text-teal-200'
                                : 'border-gray-700 bg-surface-1 text-gray-200'
                        }`}
                    >
                        {tab.tipo === 'accion' ? (
                            <Link
                                href={`/research/${encodeURIComponent(tab.tickers[0])}`}
                                className="inline-flex min-h-9 items-center font-medium hover:text-teal-200"
                            >
                                {tab.titulo}
                            </Link>
                        ) : (
                            <button
                                type="button"
                                aria-expanded={openListId === tab.id}
                                onClick={() =>
                                    setOpenListId(openListId === tab.id ? null : tab.id)}
                                className="inline-flex min-h-9 items-center gap-1.5 font-medium hover:text-teal-200"
                            >
                                {tab.titulo}
                                <span className="text-xs text-gray-400">
                                    {ti('watchlist.tabs.listCount', { count: tab.tickers.length })}
                                </span>
                            </button>
                        )}
                        <button
                            type="button"
                            aria-label={ti(
                                tab.tipo === 'lista'
                                    ? 'watchlist.tabs.deleteList'
                                    : 'watchlist.tabs.closeTab',
                                { title: tab.titulo },
                            )}
                            onClick={() => {
                                setTabs((previous) => eliminarPestana(previous, tab.id));
                                if (openListId === tab.id) setOpenListId(null);
                            }}
                            className="inline-flex size-7 items-center justify-center rounded-md text-gray-400 hover:text-gray-100"
                        >
                            <X aria-hidden="true" className="size-3.5" />
                        </button>
                    </span>
                ))}
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="min-h-9 text-gray-300 hover:text-teal-200"
                    onClick={() => setShowForm((value) => !value)}
                >
                    <ListPlus aria-hidden="true" className="size-4" />
                    {ti('watchlist.tabs.newList')}
                </Button>
            </div>

            {tabs.length === 0 && !showForm && (
                <p className="mt-1 text-sm text-gray-400">{ti('watchlist.tabs.empty')}</p>
            )}

            {openList && (
                <div className="mt-2 flex flex-wrap items-center gap-1.5 rounded-lg border border-gray-700/60 bg-surface-1 p-2">
                    {openList.tickers.map((ticker) => (
                        <span
                            key={ticker}
                            className="inline-flex items-center gap-1 rounded-md bg-surface-2 px-2 text-sm text-gray-200"
                        >
                            <Link
                                href={`/research/${encodeURIComponent(ticker)}`}
                                className="inline-flex min-h-8 items-center font-medium hover:text-teal-200"
                            >
                                {ticker}
                            </Link>
                            <button
                                type="button"
                                aria-label={ti('watchlist.tabs.closeTab', { title: ticker })}
                                onClick={() =>
                                    setTabs((previous) =>
                                        quitarTicker(previous, openList.id, ticker))}
                                className="inline-flex size-6 items-center justify-center rounded text-gray-400 hover:text-gray-100"
                            >
                                <X aria-hidden="true" className="size-3" />
                            </button>
                        </span>
                    ))}
                    {currentTicker && !openList.tickers.includes(currentTicker) && (
                        <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            className="min-h-8 text-gray-300 hover:text-teal-200"
                            onClick={() =>
                                setTabs((previous) =>
                                    anadirTicker(previous, openList.id, currentTicker))}
                        >
                            {ti('watchlist.tabs.addCurrent', { ticker: currentTicker })}
                        </Button>
                    )}
                </div>
            )}

            {showForm && (
                <div className="mt-2 grid gap-3 rounded-lg border border-gray-700/60 bg-surface-1 p-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                    <div>
                        <Label htmlFor="tabs-list-name" className="text-gray-300">
                            {ti('watchlist.tabs.listName')}
                        </Label>
                        <Input
                            id="tabs-list-name"
                            value={listName}
                            onChange={(event) => setListName(event.target.value)}
                            placeholder={ti('watchlist.tabs.listNamePlaceholder')}
                            className="h-11 border-gray-600 bg-surface-2 text-base text-gray-100 sm:h-9 sm:text-sm"
                        />
                    </div>
                    <div>
                        <Label htmlFor="tabs-list-tickers" className="text-gray-300">
                            {ti('watchlist.tabs.listTickers')}
                        </Label>
                        <Input
                            id="tabs-list-tickers"
                            value={listTickers}
                            onChange={(event) => setListTickers(event.target.value)}
                            placeholder={currentTicker ?? 'AAPL, MSFT'}
                            className="h-11 border-gray-600 bg-surface-2 text-base text-gray-100 sm:h-9 sm:text-sm"
                        />
                    </div>
                    <Button type="button" onClick={createList} className="min-h-11 sm:min-h-9">
                        {ti('watchlist.tabs.createList')}
                    </Button>
                    {error && (
                        <p role="alert" className="text-sm text-red-300 sm:col-span-3">{error}</p>
                    )}
                </div>
            )}
        </nav>
    );
}

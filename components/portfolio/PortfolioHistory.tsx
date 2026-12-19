'use client';

import { memo, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Copy, Check, Trash2 } from 'lucide-react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { InfoTip } from '@/components/ui/info-tip';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { isValidCurrencyCode } from '@/lib/format';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { createFormatters, type Formatters } from '@/lib/format';
import { t } from '@/lib/i18n/t';
import { deleteTransaction } from '@/lib/actions/portfolio.actions';
import type {
    PortfolioHistoryItem,
    PortfolioHistoryKind,
    PortfolioHistoryPage,
} from '@/lib/actions/portfolio-history.actions';
import { HISTORY_KINDS, HISTORY_PAGE_SIZE, historyHref } from './portfolio-history';
import AddTransactionButton from './AddTransactionButton';
import EditTransactionButton from './EditTransactionButton';
import ImportIBKRButton from './ImportIBKRButton';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';

const esT: TFunction = t;
const esF = createFormatters('es');

type Props = {
    page: PortfolioHistoryPage;
    userId: string;
    /**
     * Lectura fallida: se dice que no se pudo cargar y se ofrece reintento.
     * Sin este flag, una caída llegaba como lista vacía y se pintaba el
     * estado vacío normal — una afirmación falsa del historial.
     */
    error?: string | null;
};

const KIND_LABEL_KEYS = {
    all: 'portfolio.history.kindAll',
    buy: 'portfolio.history.kindBuy',
    sell: 'portfolio.history.kindSell',
    contribution: 'portfolio.history.kindContribution',
    withdrawal: 'portfolio.history.kindWithdrawal',
} as const;

const KIND_BADGE_KEYS = {
    buy: 'portfolio.transactions.typeBuy',
    sell: 'portfolio.transactions.typeSell',
    contribution: 'portfolio.history.typeContribution',
    withdrawal: 'portfolio.history.typeWithdrawal',
} as const;

/**
 * Divisa del movimiento tal y como la manda el servidor: si llega vacía o
 * con un código que Intl no acepta, el importe se OMITE en vez de
 * sustituirse por USD.
 */
function itemCurrency(currency: string | null): string | null {
    return isValidCurrencyCode(currency) ? currency : null;
}

/**
 * Texto del diálogo de borrado: nombra el movimiento exacto (tipo, cantidad,
 * ticker, fecha y precio) para que no se borre uno parecido por error.
 * Solo compras/ventas se borran desde aquí; aportaciones y retiradas son
 * flujos de caja y su corrección vive en el saldo de caja.
 */
export function describeHistoryDeletion(
    item: PortfolioHistoryItem | undefined,
    ti: TFunction = esT,
    f: Formatters = esF,
): string {
    const tail = ti('portfolio.transactions.deleteTail');
    if (!item || (item.kind !== 'buy' && item.kind !== 'sell')) {
        return ti('portfolio.transactions.deleteGeneric', { tail });
    }
    const currency = itemCurrency(item.currency);
    const kind = ti(item.kind === 'buy'
        ? 'portfolio.transactions.deleteKindBuy'
        : 'portfolio.transactions.deleteKindSell');
    const qty = item.quantity === null
        ? ti('common.na')
        : f.formatNumber(item.quantity, { maximumFractionDigits: 4 });
    const price = currency && item.price !== null ? f.formatPrice(item.price, currency) : ti('common.na');
    return ti('portfolio.transactions.deleteDetail', {
        kind,
        quantity: qty,
        symbol: item.symbol ?? ti('common.na'),
        date: f.formatUserDate(item.date),
        price,
        tail,
    });
}

type RowProps = {
    item: PortfolioHistoryItem;
    userId: string;
    deleting: boolean;
    setConfirmId: (id: string) => void;
};

// Cada movimiento es un componente memoizado: copiar un ISIN o abrir el
// diálogo de borrado de una fila no repinta las 50 de la página.
const HistoryRow = memo(function HistoryRow({ item, userId, deleting, setConfirmId }: RowProps) {
    const ti = useT();
    const f = useFormat();
    const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
    const currency = itemCurrency(item.currency);
    const money = (value: number | null) =>
        currency && value !== null ? f.formatMoney(value, currency) : null;

    // Titular de la fila: neto si el servidor lo manda; si no, bruto; en
    // flujos de caja, el importe. Nunca se deriva cantidad × precio en el
    // cliente: bruto y neto son cifras del servidor, rotuladas como tales.
    const headline = item.kind === 'contribution' || item.kind === 'withdrawal'
        ? { value: money(item.amount), tag: null as string | null }
        : item.net !== null
            ? { value: money(item.net), tag: ti('portfolio.history.netTag') }
            : item.gross !== null
                ? { value: money(item.gross), tag: ti('portfolio.history.grossTag') }
                : { value: money(item.amount), tag: null };
    // La otra magnitud (bruto si el titular es neto y viceversa) va en el
    // detalle: bruto y neto se ven los dos sin duplicar el titular.
    const otherLine = item.net !== null && item.gross !== null
        ? ti('portfolio.history.grossLine', { amount: money(item.gross) ?? ti('common.na') })
        : null;
    const feeLine = item.fees !== null && item.fees > 0
        ? ti('portfolio.history.feeLine', {
            amount: currency ? f.formatPrice(item.fees, currency) : ti('common.na'),
        })
        : null;
    const fxLine = item.fxRate !== null
        ? ti('portfolio.history.fxLine', {
            rate: f.formatNumber(item.fxRate, { maximumFractionDigits: 6 }),
        })
        : null;
    const detail = [
        item.quantity !== null && item.price !== null
            ? ti('portfolio.transactions.sharesLine', {
                quantity: f.formatNumber(item.quantity, { maximumFractionDigits: 4 }),
                price: currency ? f.formatPrice(item.price, currency) : ti('common.na'),
            })
            : item.quantity !== null
                ? ti('portfolio.history.quantityLine', {
                    quantity: f.formatNumber(item.quantity, { maximumFractionDigits: 4 }),
                })
                : null,
        otherLine,
        feeLine,
        fxLine,
    ].filter(Boolean).join(' · ');

    const copyIsin = async () => {
        if (!item.isin) return;
        try {
            await navigator.clipboard.writeText(item.isin);
            setCopyState('copied');
        } catch {
            setCopyState('failed');
        }
    };

    const isCashFlow = item.kind === 'contribution' || item.kind === 'withdrawal';
    return (
        <li className="min-w-0 px-4 py-3">
            <div className="flex min-w-0 flex-col gap-1 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                <div className="min-w-0">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                        <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                            item.kind === 'buy' || item.kind === 'contribution'
                                ? 'bg-green-500/10 text-green-400'
                                : 'bg-red-500/10 text-red-400'
                        }`}>
                            {ti(KIND_BADGE_KEYS[item.kind])}
                        </span>
                        {item.symbol ? (
                            <>
                                <CompanyLogo ticker={item.symbol} name={item.name ?? item.symbol} className="size-6 shrink-0 rounded-md" />
                                <Link prefetch={false}
                                    href={`/research/${item.symbol}`}
                                    className="inline-flex min-h-11 items-center font-semibold text-gray-100 hover:text-teal-300 sm:min-h-0"
                                >
                                    {item.symbol}
                                </Link>
                                {item.name && item.name !== item.symbol ? (
                                    <span className="min-w-0 break-words text-sm text-gray-400">{item.name}</span>
                                ) : null}
                            </>
                        ) : (
                            <span className="font-semibold text-gray-100">
                                {isCashFlow ? ti('portfolio.history.cashName') : ti(KIND_BADGE_KEYS[item.kind])}
                            </span>
                        )}
                    </div>
                    {item.kind === 'buy' && item.quantity !== null && item.quantity > 0 && item.price === 0 ? (
                        <p className="mt-1 inline-flex rounded bg-gray-500/10 px-1.5 py-0.5 text-xs text-gray-400" title={ti('portfolio.transactions.zeroCostTitle')}>
                            {ti('portfolio.transactions.zeroCostLabel')}
                        </p>
                    ) : null}
                    <p className="text-sm text-gray-500">
                        {f.formatUserDate(item.date)}
                        {item.symbol ? (
                            item.isin ? (
                                <>
                                    {' · '}
                                    <button
                                        type="button"
                                        onClick={copyIsin}
                                        aria-label={ti('portfolio.history.isinCopy', { isin: item.isin })}
                                        className="inline-flex min-h-11 items-center gap-1 break-all text-left text-gray-400 underline-offset-2 hover:text-teal-300 hover:underline sm:min-h-0"
                                    >
                                        {item.isin}
                                        {copyState === 'copied'
                                            ? <Check aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
                                            : <Copy aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />}
                                    </button>
                                    <span aria-live="polite" className="ml-1">
                                        {copyState === 'copied'
                                            ? ti('portfolio.history.isinCopied')
                                            : copyState === 'failed'
                                                ? ti('portfolio.history.isinCopyFailed')
                                                : ''}
                                    </span>
                                </>
                            ) : (
                                <>{' · '}{ti('portfolio.history.isinMissing')}</>
                            )
                        ) : null}
                    </p>
                    {item.notes.trim() ? (
                        <p className="mt-0.5 max-w-[16rem] truncate text-xs text-gray-400" title={item.notes}>
                            {item.notes}
                        </p>
                    ) : null}
                </div>
                <div className="min-w-0 sm:shrink-0 sm:text-right">
                    <p data-private-amount className="break-words font-medium tabular-nums text-gray-100">
                        {headline.value ?? '—'}
                        {headline.tag ? (
                            <span className="ml-1.5 text-xs uppercase tracking-wide text-gray-500">{headline.tag}</span>
                        ) : null}
                    </p>
                    {detail ? (
                        <p data-private-amount className="break-words text-sm tabular-nums text-gray-500">{detail}</p>
                    ) : null}
                </div>
            </div>
            {!isCashFlow && item.transactionId !== null ? (
                <div className="mt-1 flex justify-end">
                    {item.symbol && item.quantity !== null && item.price !== null && currency ? (
                        <EditTransactionButton
                            userId={userId}
                            transaction={{
                                _id: item.transactionId,
                                symbol: item.symbol,
                                type: item.kind as 'buy' | 'sell',
                                quantity: item.quantity,
                                price: item.price,
                                fees: item.fees ?? undefined,
                                date: item.date,
                                notes: item.notes,
                                currency,
                            }}
                        />
                    ) : null}
                    <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setConfirmId(item.id)}
                        disabled={deleting}
                        aria-label={ti('portfolio.transactions.deleteAria')}
                        className="h-11 w-11 p-0 text-gray-400 hover:bg-red-950/20 hover:text-red-400 md:h-9 md:w-9"
                    >
                        <Trash2 aria-hidden="true" className="h-4 w-4" />
                    </Button>
                </div>
            ) : null}
        </li>
    );
});

export default function PortfolioHistory({ page, userId, error }: Props) {
    const ti = useT();
    const f = useFormat();
    const router = useRouter();
    const [deleting, setDeleting] = useState<string | null>(null);
    const [confirmId, setConfirmId] = useState<string | null>(null);
    const confirmItem = confirmId ? page.items.find((item) => item.id === confirmId) : undefined;
    const filtered = page.kind !== 'all';
    const noHistoryAtAll = page.items.length === 0 && page.total === 0 && !filtered;

    const handleDelete = async (rowId: string, transactionId: string) => {
        setDeleting(rowId);
        try {
            const result = await deleteTransaction(userId, transactionId);
            if (result?.success === false) {
                toast.error(result.error ?? ti('portfolio.transactions.toastError'));
                return;
            }
            toast.success(ti('portfolio.transactions.toastDeleted'));
            router.refresh();
        } catch (deleteError) {
            showErrorToast(deleteError, { onRetry: () => handleDelete(rowId, transactionId) });
        } finally {
            setDeleting(null);
        }
    };

    return (
        <Card className="flex h-full flex-col border-gray-700/60">
            <CardHeader className="border-b border-gray-800/50 pb-3 pt-5">
                <CardTitle as="h2" className="flex items-center gap-1 text-base font-medium text-gray-100">
                    <span aria-hidden="true" className="h-2 w-2 rounded-full bg-blue-500" />
                    {ti('portfolio.history.title')}
                    <InfoTip label={ti('portfolio.history.title')}>
                        <p className="max-w-xs text-sm">{ti('portfolio.history.help')}</p>
                    </InfoTip>
                </CardTitle>
            </CardHeader>

            {/* Filtros como enlaces: viven en la URL (compartibles, atrás
                funciona) y el servidor filtra antes de paginar. */}
            <nav aria-label={ti('portfolio.history.filterAria')} className="flex flex-wrap gap-1 border-b border-gray-800/50 px-4 py-3">
                {HISTORY_KINDS.map((kind: PortfolioHistoryKind) => (
                    <Link prefetch={false}
                        key={kind}
                        href={historyHref(kind)}
                        aria-current={page.kind === kind ? 'page' : undefined}
                        className={`inline-flex min-h-11 items-center rounded-md px-3 text-sm font-medium ${
                            page.kind === kind
                                ? 'bg-gray-700 text-white'
                                : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'
                        }`}
                    >
                        {ti(KIND_LABEL_KEYS[kind])}
                    </Link>
                ))}
            </nav>

            {page.total > 0 ? (
                <nav aria-label={ti('portfolio.transactions.navAria')} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm text-gray-400">
                    <span>
                        {page.items.length
                            ? `${f.formatNumber(page.offset + 1)}-${f.formatNumber(page.offset + page.items.length)} ${ti('portfolio.transactions.of')} ${f.formatNumber(page.total)}`
                            : `0 ${ti('portfolio.transactions.of')} ${f.formatNumber(page.total)}`}
                    </span>
                    {page.offset > 0 ? (
                        <Button asChild variant="outline" className="min-h-11">
                            <Link prefetch={false} href={historyHref(page.kind, Math.max(0, page.offset - HISTORY_PAGE_SIZE))}>
                                {ti('portfolio.transactions.prev')}
                            </Link>
                        </Button>
                    ) : null}
                    {page.hasMore && page.nextOffset !== null ? (
                        <Button asChild variant="outline" className="min-h-11">
                            <Link prefetch={false} href={historyHref(page.kind, page.nextOffset)}>
                                {ti('portfolio.transactions.next')}
                            </Link>
                        </Button>
                    ) : null}
                </nav>
            ) : null}

            <CardContent className="flex-1 overflow-hidden p-0">
                {error ? (
                    <div className="flex flex-col items-center gap-3 px-4 py-12 text-center" role="alert">
                        <p className="text-sm text-gray-300">{ti('portfolio.history.loadError')}</p>
                        <Button variant="outline" className="min-h-11" onClick={() => router.refresh()}>
                            {ti('common.actions.retry')}
                        </Button>
                    </div>
                ) : page.items.length === 0 ? (
                    <div className="px-4 py-12 text-center">
                        {noHistoryAtAll ? (
                            <>
                                <p className="mb-1 text-sm font-medium text-gray-300">{ti('portfolio.transactions.emptyTitle')}</p>
                                <p className="mb-4 text-sm text-gray-500">{ti('portfolio.transactions.emptyHint')}</p>
                                <div className="flex flex-wrap justify-center gap-2">
                                    <AddTransactionButton userId={userId} />
                                    <ImportIBKRButton userId={userId} />
                                </div>
                            </>
                        ) : filtered && page.total === 0 ? (
                            <p className="text-sm text-gray-500">{ti('portfolio.history.emptyFiltered')}</p>
                        ) : (
                            <>
                                <p className="mb-4 text-sm text-gray-500">{ti('portfolio.transactions.emptyPage')}</p>
                                <Button asChild variant="outline" className="min-h-11">
                                    <Link prefetch={false} href={historyHref(page.kind)}>
                                        {ti('portfolio.transactions.firstPage')}
                                    </Link>
                                </Button>
                            </>
                        )}
                    </div>
                ) : (
                    <ul className="divide-y divide-gray-800/50">
                        {page.items.map((item) => (
                            <HistoryRow
                                key={`${item.kind}-${item.id}`}
                                item={item}
                                userId={userId}
                                deleting={deleting === item.id}
                                setConfirmId={setConfirmId}
                            />
                        ))}
                    </ul>
                )}
            </CardContent>

            <ConfirmDialog
                open={confirmId !== null}
                onOpenChange={(next) => { if (!next) setConfirmId(null); }}
                title={ti('portfolio.transactions.confirmTitle')}
                description={describeHistoryDeletion(confirmItem, ti, f)}
                onConfirm={() => { if (confirmItem?.transactionId) handleDelete(confirmItem.id, confirmItem.transactionId); }}
            />
        </Card>
    );
}

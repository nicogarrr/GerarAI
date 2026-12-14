'use client';

import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { isValidCurrencyCode } from '@/lib/format';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { createFormatters, type Formatters } from '@/lib/format';
import { t } from '@/lib/i18n/t';

const esT: TFunction = t;
const esF = createFormatters('es');
import { memo, useState } from 'react';
import Link from 'next/link';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Trash2 } from 'lucide-react';
import { deleteTransaction } from '@/lib/actions/portfolio.actions';
import type { PortfolioTransaction } from '@/lib/actions/portfolio.actions';
import { useRouter } from 'next/navigation';
import EditTransactionButton from './EditTransactionButton';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import ImportIBKRButton from './ImportIBKRButton';
import AddTransactionButton from './AddTransactionButton';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { hasTransactionFilters, transactionsHref, type TransactionFilters } from '@/lib/portfolio/transaction-filters';


type Props = {
  transactions: PortfolioTransaction[];
  page?: { total: number; offset: number; filters?: TransactionFilters };
  userId: string;
  /**
   * Lectura fallida: la pestaña dice que no se pudieron cargar y ofrece
   * reintento. Sin este flag, una caída llegaba como `[]` y se pintaba el
   * estado vacío normal — una afirmación falsa del ledger (F1, misma regla
   * que el carril «Para ti» de noticias).
   */
  error?: string | null;
};

/**
 * Divisa del movimiento tal y como la persiste el ledger
 * (`ResearchPortfolioTransaction.currency`, no null): si aun así llega vacía o
 * con un código que Intl no acepta, el importe se OMITE (NA) en vez de
 * sustituirse por USD.
 */
function transactionCurrency(currency: string | undefined): string | null {
  return isValidCurrencyCode(currency) ? currency : null;
}

/** Mismo texto que `ZERO_COST_REVIEW_LABEL` del backend (informe fiscal). */
export const ZERO_COST_REVIEW_LABEL = 'Coste 0 (regalo / spin-off): revisar';

/**
 * Compra con cantidad positiva a precio 0 (regalo, spin-off, liberadas): la
 * misma regla que `is_zero_cost_buy` del backend. Se acepta, pero su base de
 * coste 0 cambia la ganancia fiscal de la venta, así que se marca para revisar.
 */
export function isZeroCostBuy(tx: Pick<PortfolioTransaction, 'type' | 'quantity' | 'price'>): boolean {
  return tx.type === 'buy' && Number.isFinite(tx.quantity) && tx.quantity > 0 && tx.price === 0;
}

/**
 * Texto del diálogo de borrado: nombra el movimiento exacto (tipo, cantidad,
 * ticker, fecha y precio) para que no se borre uno parecido por error, y avisa
 * de que no se puede deshacer.
 */
export function describeDeletion(tx: PortfolioTransaction | undefined, ti: TFunction = esT, f: Formatters = esF): string {
  const tail = ti('portfolio.transactions.deleteTail');
  if (!tx) return ti('portfolio.transactions.deleteGeneric', { tail });
  const currency = transactionCurrency(tx.currency);
  const kind = ti(tx.type === 'buy' ? 'portfolio.transactions.deleteKindBuy' : 'portfolio.transactions.deleteKindSell');
  const qty = f.formatNumber(tx.quantity, { maximumFractionDigits: 4 });
  const price = currency ? f.formatPrice(tx.price, currency) : ti('common.na');
  return ti('portfolio.transactions.deleteDetail', { kind, quantity: qty, symbol: tx.symbol, date: f.formatUserDate(tx.date), price, tail });
}

type TransactionRowProps = {
  tx: PortfolioTransaction;
  userId: string;
  deleting: boolean;
  setConfirmId: (id: string) => void;
};

// Cada movimiento es un componente memoizado: abrir o cancelar «Eliminar» o el
// estado «borrando» de una fila ya no vuelve a pintar toda la página de
// movimientos (50 filas, cada una con su diálogo de edición), solo la afectada.
const TransactionRow = memo(function TransactionRow({ tx, userId, deleting, setConfirmId }: TransactionRowProps) {
  const ti = useT();
  const f = useFormat();
  const currency = transactionCurrency(tx.currency);
  // El backend no manda importe por movimiento (solo cantidad,
  // precio y comisiones), así que el único número derivable es el
  // nocional cantidad x precio: se rotula «bruto» porque no
  // descuenta las comisiones que el ledger guarda aparte. Antes
  // se pintaba como si fuera el importe del movimiento.
  const gross = tx.quantity * tx.price;
  return (
    <div className="p-4 hover:bg-gray-800/30 transition-colors group">
      <div className="flex flex-col gap-2 mb-1 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-center gap-3">
          <div className={`h-8 w-8 rounded-full flex items-center justify-center ${tx.type === 'buy' ? 'bg-green-500/10 text-green-400' : 'bg-red-500/10 text-red-500'
            }`}>
            {tx.type === 'buy' ? '+' : '-'}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <CompanyLogo ticker={tx.symbol} name={tx.symbol} className="size-7 shrink-0 rounded-md" />
              <Link prefetch={false}
                href={`/research/${tx.symbol}`}
                className="inline-flex min-h-[44px] items-center font-bold text-gray-200 hover:text-teal-300 transition-colors"
              >
                {tx.symbol}
              </Link>
              <span className={`text-xs px-1.5 py-0.5 rounded ${tx.type === 'buy' ? 'bg-green-500/10 text-green-400' : 'bg-red-500/10 text-red-400'
                }`}>
                {tx.type === 'buy' ? ti('portfolio.transactions.typeBuy') : ti('portfolio.transactions.typeSell')}
              </span>
            </div>
            {isZeroCostBuy(tx) ? (
              <p
                className="mt-1 inline-flex rounded bg-gray-500/10 px-1.5 py-0.5 text-xs text-gray-400"
                title={ti('portfolio.transactions.zeroCostTitle')}
              >
                {ti('portfolio.transactions.zeroCostLabel')}
              </p>
            ) : null}
            <p className="text-xs text-gray-500 mt-0.5">
              {f.formatUserDate(tx.date)}
            </p>
            {tx.notes?.trim() ? (
              <p className="mt-0.5 max-w-[16rem] truncate text-xs text-gray-400" title={tx.notes}>
                {tx.notes}
              </p>
            ) : null}
          </div>
        </div>
        <div className="pl-11 sm:pl-0 sm:text-right">
          <p data-private-amount className="font-medium text-gray-200">
            {currency ? f.formatMoney(gross, currency) : ti('common.na')}
            <span className="ml-1.5 text-xs uppercase tracking-wide text-gray-500">{ti('portfolio.transactions.grossTag')}</span>
          </p>
          <p data-private-amount className="text-xs text-gray-500">
            {ti('portfolio.transactions.sharesLine', { quantity: f.formatNumber(tx.quantity, { maximumFractionDigits: 4 }), price: currency ? f.formatPrice(tx.price, currency) : ti('common.na') })}
          </p>
          {/* Las comisiones se guardaban (alta, edición, IBKR) pero no se
              veían en ningún sitio de Movimientos. */}
          {tx.fees !== undefined && Number.isFinite(tx.fees) && tx.fees > 0 ? (
            <p className="text-xs text-gray-500">
              {ti('portfolio.transactions.feeLabel', { amount: currency ? f.formatPrice(tx.fees, currency) : ti('common.na') })}
            </p>
          ) : null}
        </div>
      </div>

      {/* Acciones siempre visibles en táctil, solo hover en escritorio */}
      <div className="flex justify-end gap-2 mt-2 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100 transition-opacity">
        <EditTransactionButton transaction={tx} userId={userId} />
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setConfirmId(tx._id)}
          disabled={deleting}
          aria-label={ti('portfolio.transactions.deleteAria')}
          className="h-11 w-11 p-0 text-gray-400 hover:text-red-400 hover:bg-red-950/20 md:h-7 md:w-7"
        >
          <Trash2 className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  );
});

export default function PortfolioTransactions({ transactions, userId, page, error }: Props) {
  const ti = useT();
  const f = useFormat();
  const router = useRouter();
  const [deleting, setDeleting] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const confirmTx = confirmId ? transactions.find((tx) => tx._id === confirmId) : undefined;
  // Sin ningún movimiento (no solo esta página vacía): primer uso, se ofrecen
  // las dos formas de empezar en vez de «Sin movimientos en esta página».
  const filters = page?.filters;
  const filtered = hasTransactionFilters(filters);
  // defaultValue no actualiza un control ya editado. Al cambiar de página o
  // filtro (incluido Atrás), los dos campos deben reflejar la consulta aplicada.
  const filterKey = transactionsHref(filters, page?.offset);
  const noTransactionsAtAll = transactions.length === 0 && (!page || page.total === 0) && !filtered;

  const handleDelete = async (transactionId: string) => {
    setDeleting(transactionId);
    try {
      const result = await deleteTransaction(userId, transactionId);
      // Rechazo del ledger (una venta posterior se quedaría sin acciones): motivo en español, sin «Reintentar».
      if (result?.success === false) {
        toast.error(result.error ?? ti('portfolio.transactions.toastError'));
        return;
      }
      toast.success(ti('portfolio.transactions.toastDeleted'));
      router.refresh();
    } catch (error) {
      showErrorToast(error, { onRetry: () => handleDelete(transactionId) });
    } finally {
      setDeleting(null);
    }
  };

  return (
    <Card className="border-gray-700/60 h-full flex flex-col">
      <CardHeader className="pb-3 pt-5 border-b border-gray-800/50">
        <CardTitle as="h2" className="text-gray-100 text-base font-medium flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-blue-500"></span>
          {ti('portfolio.transactions.title')}
        </CardTitle>
        {transactions.length > 0 ? (
          <p className="mt-1 text-xs leading-4 text-gray-500">
            {ti('portfolio.transactions.grossNote')}
          </p>
        ) : null}
      </CardHeader>
      {page && (page.total > 0 || filtered) ? (
        // Formulario GET: los filtros viven en la URL (se pueden compartir y
        // la paginación los conserva) y el backend filtra antes de paginar.
        <form method="get" action="/portfolio" role="search" aria-label={ti('portfolio.transactions.filterAria')} className="flex flex-wrap items-end gap-2 border-b border-gray-800/50 px-4 py-3 text-sm">
          <input type="hidden" name="tab" value="movimientos" />
          <label className="grid gap-1 text-xs text-gray-400">
            {ti('common.labels.ticker')}
            <input key={filterKey} name="ticker" defaultValue={filters?.ticker ?? ''} placeholder={ti('portfolio.transactions.filterAll')} autoCapitalize="characters" maxLength={32}
              className="min-h-11 w-28 rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-100 sm:text-sm md:min-h-9" />
          </label>
          <label className="grid gap-1 text-xs text-gray-400">
            {ti('portfolio.transactions.filterType')}
            <select key={filterKey} name="type" defaultValue={filters?.type ?? ''} className="min-h-11 rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-100 sm:text-sm md:min-h-9">
              <option value="">{ti('portfolio.transactions.filterAll')}</option>
              <option value="buy">{ti('portfolio.transactions.typeBuys')}</option>
              <option value="sell">{ti('portfolio.transactions.typeSells')}</option>
            </select>
          </label>
          <Button type="submit" variant="outline" className="min-h-11 md:min-h-9">{ti('portfolio.transactions.filterSubmit')}</Button>
          {filtered ? (
            <Button asChild variant="ghost" className="min-h-11 md:min-h-9"><Link prefetch={false} href={transactionsHref(undefined)}>{ti('portfolio.transactions.filterClear')}</Link></Button>
          ) : null}
        </form>
      ) : null}
      {page && page.total > 0 ? <nav aria-label={ti('portfolio.transactions.navAria')} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm text-gray-400">
        <span>{transactions.length ? `${f.formatNumber(page.offset + 1)}-${f.formatNumber(page.offset + transactions.length)} ${ti('portfolio.transactions.of')} ${f.formatNumber(page.total)}` : `0 ${ti('portfolio.transactions.of')} ${f.formatNumber(page.total)}`}</span>
        {page.offset > 0 ? <Button asChild variant="outline" className="min-h-11"><Link prefetch={false} href={transactionsHref(filters, Math.max(0, page.offset - 50))}>{ti('portfolio.transactions.prev')}</Link></Button> : null}
        {page.offset + transactions.length < page.total ? <Button asChild variant="outline" className="min-h-11"><Link prefetch={false} href={transactionsHref(filters, page.offset + 50)}>{ti('portfolio.transactions.next')}</Link></Button> : null}
      </nav> : null}
      <CardContent className="p-0 flex-1 overflow-hidden">
        {error ? (
          <div className="flex flex-col items-center gap-3 px-4 py-12 text-center" role="alert">
            <p className="text-sm text-gray-300">{ti('portfolio.transactions.loadError')}</p>
            {/* Reintento = refetch de la URL actual (pestaña, filtros y página
                intactos): un enlace a /portfolio devuelve a Resumen y otro a la
                misma URL no refetchea desde caché. */}
            <Button variant="outline" className="min-h-11" onClick={() => router.refresh()}>
              {ti('common.actions.retry')}
            </Button>
          </div>
        ) : transactions.length === 0 ? (
          <div className="text-center py-12 px-4">
            <div className="h-10 w-10 bg-gray-800/50 rounded-full flex items-center justify-center mx-auto mb-3">
              <span className="text-gray-500">?</span>
            </div>
            {noTransactionsAtAll ? (
              <>
                <p className="text-gray-300 text-sm font-medium mb-1">{ti('portfolio.transactions.emptyTitle')}</p>
                <p className="text-gray-500 text-sm mb-4">{ti('portfolio.transactions.emptyHint')}</p>
                <div className="flex flex-wrap justify-center gap-2">
                  <AddTransactionButton userId={userId} />
                  <ImportIBKRButton userId={userId} />
                </div>
              </>
            ) : (
              filtered && page?.total === 0 ? (
                <p className="text-gray-500 text-sm">{ti('portfolio.transactions.emptyFiltered')}</p>
              ) : (
                <>
                  <p className="text-gray-500 text-sm mb-4">{ti('portfolio.transactions.emptyPage')}</p>
                  <Button asChild variant="outline" className="min-h-11">
                    <Link prefetch={false} href={transactionsHref(filters)}>{ti('portfolio.transactions.firstPage')}</Link>
                  </Button>
                </>
              )
            )}
          </div>
        ) : (
          <div className="overflow-y-auto h-full max-h-[400px] scrollbar-thin scrollbar-thumb-gray-800 scrollbar-track-transparent">
            <div className="divide-y divide-gray-800/50">
              {transactions.map((tx) => (
                <TransactionRow
                  key={tx._id}
                  tx={tx}
                  userId={userId}
                  deleting={deleting === tx._id}
                  setConfirmId={setConfirmId}
                />
              ))}
            </div>
          </div>
        )}
      </CardContent>
      <ConfirmDialog
        open={confirmId !== null}
        onOpenChange={(next) => { if (!next) setConfirmId(null); }}
        title={ti('portfolio.transactions.confirmTitle')}
        description={describeDeletion(confirmTx, ti, f)}
        onConfirm={() => { if (confirmId) handleDelete(confirmId); }}
      />
    </Card>
  );
}

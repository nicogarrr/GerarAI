'use client';

import { useCallback, useEffect, useState } from 'react';
import { Building2, Coins, Landmark, Plus } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  createManualNetWorthItem,
  deleteManualNetWorthItem,
  getManualNetWorth,
  updateManualNetWorthItem,
} from '@/lib/actions/manual-net-worth.actions';
import { todayLocal } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import {
  isManualNetWorthStale,
  manualNetWorthTotals,
  signedManualAmount,
  type ManualNetWorthItem,
  type ManualNetWorthKind,
} from '@/lib/portfolio/manual-net-worth';

const CURRENCIES = ['EUR', 'USD', 'GBP', 'CHF', 'JPY', 'CAD', 'AUD'] as const;
const KINDS: ManualNetWorthKind[] = ['debt', 'real_estate', 'crypto'];

const KIND_ICON = {
  debt: Landmark,
  real_estate: Building2,
  crypto: Coins,
} as const;

/**
 * Patrimonio fuera de la cartera, declarado a mano: deuda, inmuebles y
 * cripto. Cada cifra lleva su fecha y la etiqueta «sin verificar»; no se
 * suma al valor ni a la rentabilidad de la cartera, y la cripto no se
 * recalcula con precio en vivo. Los totales van por divisa.
 */
export default function ManualNetWorthPanel({ baseCurrency }: { baseCurrency: string }) {
  const t = useT();
  const f = useFormat();
  const locale = useLocale();
  const [items, setItems] = useState<ManualNetWorthItem[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [editing, setEditing] = useState<ManualNetWorthItem | 'new' | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);

  const load = useCallback(() => {
    getManualNetWorth()
      .then((data) => { setItems(data.items); setLoadError(false); })
      .catch(() => setLoadError(true));
  }, []);

  useEffect(load, [load]);

  const totals = items ? manualNetWorthTotals(items) : [];
  const today = todayLocal();

  async function remove(item: ManualNetWorthItem) {
    setDeletingId(item.id);
    const result = await deleteManualNetWorthItem(item.id);
    setDeletingId(null);
    setConfirmDeleteId(null);
    if (!result.ok) {
      toast.error(t('portfolio.manualNetWorth.deleteError'));
      return;
    }
    setItems((current) => (current ?? []).filter((row) => row.id !== item.id));
    toast.success(t('portfolio.manualNetWorth.deleted'));
  }

  return (
    <section
      aria-label={t('portfolio.manualNetWorth.title')}
      className="surface-card mt-6 rounded-xl border border-gray-700/60 bg-surface-1 p-4 sm:p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-gray-100">
            {t('portfolio.manualNetWorth.title')}
          </h2>
          <p className="mt-1 max-w-2xl text-sm text-gray-400">
            {t('portfolio.manualNetWorth.description')}
          </p>
        </div>
        <Button type="button" variant="outline" className="gap-2" onClick={() => setEditing('new')}>
          <Plus aria-hidden="true" className="h-4 w-4" />
          {t('portfolio.manualNetWorth.add')}
        </Button>
      </div>

      {loadError ? (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-red-300">
            {t('portfolio.manualNetWorth.loadError')}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={load}>
            {t('common.actions.retry')}
          </Button>
        </div>
      ) : items === null ? (
        <div className="mt-4 h-16 animate-pulse rounded-lg bg-gray-800/50" role="status" aria-label={t('portfolio.tabs.loadingSection')} />
      ) : items.length === 0 ? (
        <p className="mt-4 text-sm text-gray-400">{t('portfolio.manualNetWorth.empty')}</p>
      ) : (
        <>
          <div className="mt-4 flex flex-wrap gap-3">
            {totals.map((total) => (
              <div key={total.currency} className="rounded-lg bg-gray-800/60 p-3">
                <p className="text-sm text-gray-400">
                  {t('portfolio.manualNetWorth.netLabel', { currency: total.currency })}
                </p>
                <p className="text-2xl font-bold tabular-nums text-gray-50">
                  {f.formatMoney(total.net, total.currency)}
                </p>
                <p className="mt-1 text-sm text-gray-400">
                  {t('portfolio.manualNetWorth.assetsLabel', {
                    amount: f.formatMoney(total.assets, total.currency),
                  })}
                  {' · '}
                  {t('portfolio.manualNetWorth.debtsLabel', {
                    amount: f.formatMoney(total.debts, total.currency),
                  })}
                </p>
                <p className="text-sm text-gray-500">
                  {t('portfolio.manualNetWorth.oldestLabel', {
                    date: f.formatDate(total.oldest_as_of),
                  })}
                  {isManualNetWorthStale(total.oldest_as_of, today)
                    ? ` · ${t('portfolio.manualNetWorth.stale')}`
                    : ''}
                </p>
              </div>
            ))}
          </div>

          <ul className="mt-4 divide-y divide-gray-800">
            {items.map((item) => {
              const Icon = KIND_ICON[item.kind];
              const stale = isManualNetWorthStale(item.as_of, today);
              return (
                <li key={item.id} className="flex flex-wrap items-center gap-3 py-3">
                  <Icon aria-hidden="true" className="h-5 w-5 shrink-0 text-gray-400" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-gray-100">{item.label}</p>
                    <p className="text-sm text-gray-500">
                      {t(
                        item.kind === 'debt'
                          ? 'portfolio.manualNetWorth.kindDebt'
                          : item.kind === 'real_estate'
                            ? 'portfolio.manualNetWorth.kindRealEstate'
                            : 'portfolio.manualNetWorth.kindCrypto',
                      )}
                      {' · '}
                      {t('portfolio.manualNetWorth.declared')}
                      {' · '}
                      {t('portfolio.manualNetWorth.asOf', { date: f.formatDate(item.as_of) })}
                      {stale ? ` · ${t('portfolio.manualNetWorth.stale')}` : ''}
                      {item.kind === 'crypto' && item.quantity != null && item.symbol
                        ? ` · ${t('portfolio.manualNetWorth.quantityValue', {
                            quantity: f.formatNumber(item.quantity),
                            symbol: item.symbol,
                          })}`
                        : ''}
                    </p>
                  </div>
                  <p
                    className={`text-base font-semibold tabular-nums ${
                      item.kind === 'debt' ? 'text-bad' : 'text-gray-100'
                    }`}
                  >
                    {f.formatMoney(signedManualAmount(item), item.currency, {
                      signDisplay: 'auto',
                    })}
                  </p>
                  {confirmDeleteId === item.id ? (
                    <div className="flex items-center gap-2">
                      <span className="text-sm text-gray-300">
                        {t('portfolio.manualNetWorth.confirmDelete', { label: item.label })}
                      </span>
                      <Button
                        type="button"
                        variant="destructive"
                        size="sm"
                        disabled={deletingId === item.id}
                        onClick={() => remove(item)}
                      >
                        {t('portfolio.manualNetWorth.delete')}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setConfirmDeleteId(null)}
                      >
                        {t('common.actions.cancel')}
                      </Button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      <Button type="button" variant="outline" size="sm" onClick={() => setEditing(item)}>
                        {t('portfolio.manualNetWorth.edit')}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => setConfirmDeleteId(item.id)}
                      >
                        {t('portfolio.manualNetWorth.delete')}
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {editing !== null ? (
        <ManualNetWorthDialog
          key={editing === 'new' ? 'new' : editing.id}
          item={editing === 'new' ? null : editing}
          baseCurrency={baseCurrency}
          locale={locale}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setItems((current) => {
              const rows = current ?? [];
              return rows.some((row) => row.id === saved.id)
                ? rows.map((row) => (row.id === saved.id ? saved : row))
                : [...rows, saved];
            });
            setEditing(null);
          }}
        />
      ) : null}
    </section>
  );
}

function ManualNetWorthDialog({
  item,
  baseCurrency,
  locale,
  onClose,
  onSaved,
}: {
  item: ManualNetWorthItem | null;
  baseCurrency: string;
  locale: string;
  onClose: () => void;
  onSaved: (item: ManualNetWorthItem) => void;
}) {
  const t = useT();
  const f = useFormat();
  const [kind, setKind] = useState<ManualNetWorthKind>(item?.kind ?? 'debt');
  const [label, setLabel] = useState(item?.label ?? '');
  const [currency, setCurrency] = useState(
    (item?.currency ?? baseCurrency ?? 'EUR').toUpperCase(),
  );
  const [amount, setAmount] = useState(
    item ? f.formatNumberForInput(item.amount) : '',
  );
  const [quantity, setQuantity] = useState(
    item?.quantity != null ? f.formatNumberForInput(item.quantity) : '',
  );
  const [symbol, setSymbol] = useState(item?.symbol ?? '');
  const [asOf, setAsOf] = useState(item?.as_of ?? todayLocal());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const currencies = Array.from(new Set([currency, baseCurrency, ...CURRENCIES]))
    .filter((code): code is string => Boolean(code && /^[A-Za-z]{3}$/.test(code)))
    .map((code) => code.toUpperCase());

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (!label.trim()) {
      setError(t('portfolio.manualNetWorth.errorLabel'));
      return;
    }
    const parsedAmount = parseLocalizedNumber(amount, locale);
    if (parsedAmount === null || parsedAmount < 0) {
      setError(t('portfolio.manualNetWorth.errorAmount'));
      return;
    }
    let parsedQuantity: number | null = null;
    if (kind === 'crypto' && quantity.trim()) {
      parsedQuantity = parseLocalizedNumber(quantity, locale);
      if (parsedQuantity === null || parsedQuantity <= 0 || !symbol.trim()) {
        setError(t('portfolio.manualNetWorth.errorQuantity'));
        return;
      }
    }
    const input = {
      kind,
      label: label.trim(),
      currency,
      amount: parsedAmount,
      quantity: parsedQuantity,
      symbol: kind === 'crypto' && symbol.trim() ? symbol.trim().toUpperCase() : null,
      asOf,
    };
    setPending(true);
    const result = item
      ? await updateManualNetWorthItem(item.id, input)
      : await createManualNetWorthItem(input);
    setPending(false);
    if (!result.ok) {
      setError(result.message || t('portfolio.manualNetWorth.saveError'));
      return;
    }
    toast.success(t('portfolio.manualNetWorth.saved'));
    onSaved(result.item);
  }

  const selectClass =
    'h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-100';
  const inputClass = 'border-gray-700 bg-gray-800 text-gray-100';

  return (
    <Dialog open onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto border-gray-700 bg-gray-900 text-gray-100 sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('portfolio.manualNetWorth.title')}</DialogTitle>
          <DialogDescription className="text-gray-400">
            {t('portfolio.manualNetWorth.description')}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4" aria-busy={pending}>
          <div className="space-y-1.5">
            <Label htmlFor="mnw-kind" className="text-gray-300">
              {t('portfolio.manualNetWorth.kindLabel')}
            </Label>
            <select
              id="mnw-kind"
              value={kind}
              onChange={(event) => setKind(event.target.value as ManualNetWorthKind)}
              className={selectClass}
            >
              {KINDS.map((value) => (
                <option key={value} value={value}>
                  {t(
                    value === 'debt'
                      ? 'portfolio.manualNetWorth.kindDebt'
                      : value === 'real_estate'
                        ? 'portfolio.manualNetWorth.kindRealEstate'
                        : 'portfolio.manualNetWorth.kindCrypto',
                  )}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="mnw-label" className="text-gray-300">
              {t('portfolio.manualNetWorth.labelLabel')}
            </Label>
            <Input
              id="mnw-label"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder={t(
                kind === 'debt'
                  ? 'portfolio.manualNetWorth.labelPlaceholderDebt'
                  : kind === 'real_estate'
                    ? 'portfolio.manualNetWorth.labelPlaceholderRealEstate'
                    : 'portfolio.manualNetWorth.labelPlaceholderCrypto',
              )}
              maxLength={120}
              className={inputClass}
              required
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="mnw-currency" className="text-gray-300">
                {t('portfolio.manualNetWorth.currencyLabel')}
              </Label>
              <select
                id="mnw-currency"
                value={currency}
                onChange={(event) => setCurrency(event.target.value)}
                className={selectClass}
              >
                {currencies.map((code) => (
                  <option key={code} value={code}>{code}</option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="mnw-amount" className="text-gray-300">
                {t(
                  kind === 'debt'
                    ? 'portfolio.manualNetWorth.amountLabelDebt'
                    : kind === 'real_estate'
                      ? 'portfolio.manualNetWorth.amountLabelRealEstate'
                      : 'portfolio.manualNetWorth.amountLabelCrypto',
                  { currency },
                )}
              </Label>
              <Input
                id="mnw-amount"
                inputMode="decimal"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                placeholder="0,00"
                className={inputClass}
                required
              />
            </div>
          </div>
          {kind === 'crypto' ? (
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label htmlFor="mnw-quantity" className="text-gray-300">
                  {t('portfolio.manualNetWorth.quantityLabel')}
                </Label>
                <Input
                  id="mnw-quantity"
                  inputMode="decimal"
                  value={quantity}
                  onChange={(event) => setQuantity(event.target.value)}
                  placeholder="0,00"
                  className={inputClass}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="mnw-symbol" className="text-gray-300">
                  {t('portfolio.manualNetWorth.symbolLabel')}
                </Label>
                <Input
                  id="mnw-symbol"
                  value={symbol}
                  onChange={(event) => setSymbol(event.target.value)}
                  placeholder={t('portfolio.manualNetWorth.symbolPlaceholder')}
                  maxLength={20}
                  className={inputClass}
                />
              </div>
            </div>
          ) : null}
          <div className="space-y-1.5">
            <Label htmlFor="mnw-date" className="text-gray-300">
              {t('portfolio.manualNetWorth.dateLabel')}
            </Label>
            <Input
              id="mnw-date"
              type="date"
              value={asOf}
              max={todayLocal()}
              onChange={(event) => setAsOf(event.target.value)}
              className={inputClass}
              required
            />
          </div>
          <p className="text-sm leading-5 text-gray-500">
            {t('portfolio.manualNetWorth.hint')}
          </p>
          {error ? (
            <p role="alert" className="text-sm text-red-300">{error}</p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
              {t('common.actions.cancel')}
            </Button>
            <Button type="submit" disabled={pending}>
              {pending
                ? t('portfolio.manualNetWorth.saving')
                : t('portfolio.manualNetWorth.save')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

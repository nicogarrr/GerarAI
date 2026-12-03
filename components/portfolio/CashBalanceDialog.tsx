'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Wallet } from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { getPortfolioCashBalances, savePortfolioCash } from '@/lib/actions/portfolio.actions';
import { todayLocal } from '@/lib/format';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';

// Divisas habituales con tipo BCE; el backend acepta cualquier ISO 4217.
const CURRENCIES = [
    'EUR', 'USD', 'GBP', 'CHF', 'JPY', 'CAD', 'AUD', 'DKK', 'SEK', 'NOK',
    'HKD', 'SGD', 'CNY', 'CNH', 'INR', 'KRW', 'BRL', 'MXN', 'NZD', 'ZAR',
    'PLN', 'TRY', 'ILS', 'TWD', 'THB', 'AED',
] as const;

// Rango y precisión que acepta el backend (CashBalanceInput): ±9999999999999999.99
// con un máximo de dos decimales. Fuera de eso el motor responde 422 con un
// resumen técnico; aquí se avisa antes con el mismo mensaje de importe inválido.
const MAX_CASH_ABS = 9999999999999999.99;
function isStorableCash(value: number): boolean {
    if (!Number.isFinite(value) || Math.abs(value) > MAX_CASH_ABS) return false;
    return Math.abs(value * 100 - Math.round(value * 100)) < 1e-6;
}

type CashRow = { currency: string; balance: number; as_of?: string | null };

/**
 * Foto manual del efectivo disponible por divisa. No crea una operación:
 * escribe el mismo saldo que usa el importador IBKR para que resumen, riesgo
 * y snapshots dejen de ignorar el dinero fuera de las posiciones.
 */
export default function CashBalanceDialog({ baseCurrency }: { baseCurrency: string }) {
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    const router = useRouter();
    const [open, setOpen] = useState(false);
    const [currency, setCurrency] = useState((baseCurrency || 'EUR').toUpperCase());
    const [balances, setBalances] = useState<CashRow[]>([]);
    const [mode, setMode] = useState<'set' | 'add'>('set');
    const [amount, setAmount] = useState('');
    const [asOf, setAsOf] = useState(todayLocal());
    const [loading, setLoading] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // El importe inválido se marca en su campo; el fallo de carga ofrece reintento.
    const [amountInvalid, setAmountInvalid] = useState(false);
    const [loadFailed, setLoadFailed] = useState(false);
    const [reloadKey, setReloadKey] = useState(0);
    const amountRef = useRef<HTMLInputElement>(null);

    const currencies = Array.from(new Set([baseCurrency, ...balances.map((row) => row.currency), ...CURRENCIES]))
        .filter((code): code is string => Boolean(code && /^[A-Za-z]{3}$/.test(code)))
        .map((code) => code.toUpperCase());

    const current = balances.find((row) => row.currency.toUpperCase() === currency.toUpperCase()) ?? null;
    const currentBalance = current?.balance ?? 0;
    const parsedAmount = parseLocalizedNumber(amount, locale);
    const finalBalance = mode === 'add' && parsedAmount !== null ? currentBalance + parsedAmount : parsedAmount;

    useEffect(() => {
        if (!open) return;
        let active = true;
        setLoading(true);
        setError(null);
        setLoadFailed(false);
        getPortfolioCashBalances()
            .then((rows) => {
                if (!active) return;
                setBalances(rows);
                const row = rows.find((item) => item.currency.toUpperCase() === currency.toUpperCase()) ?? null;
                setMode('set');
                setAmount(row ? f.formatNumberForInput(row.balance) : '');
                setAsOf(row?.as_of ?? todayLocal());
            })
            .catch(() => {
                if (active) { setError(t('portfolio.cashBalance.loadError')); setLoadFailed(true); }
            })
            .finally(() => {
                if (active) setLoading(false);
            });
        return () => { active = false; };
    }, [open, currency, f, t, reloadKey]);

    // Cerrar por cualquier vía (Cancelar, Esc, guardado) deja el formulario sin
    // marcas de error: reabrir no debe apuntar a un mensaje que ya no existe.
    function close() {
        setOpen(false);
        setError(null);
        setAmountInvalid(false);
    }

    async function submit(event: React.FormEvent<HTMLFormElement>) {
        event.preventDefault();
        setError(null);
        setAmountInvalid(false);
        const balance = parseLocalizedNumber(amount, locale);
        const target = balance === null ? null : mode === 'add' ? currentBalance + balance : balance;
        if (balance === null || target === null || !isStorableCash(balance) || !isStorableCash(target)) {
            setError(t('portfolio.cashBalance.errorAmount'));
            setAmountInvalid(true);
            amountRef.current?.focus();
            return;
        }
        setPending(true);
        try {
            const result = await savePortfolioCash({ currency, balance: target, asOf });
            if (!result.ok) {
                setError(result.message);
                return;
            }
            toast.success(t('portfolio.cashBalance.saved', {
                amount: f.formatMoney(result.balance, result.currency),
            }));
            close();
            setAmount('');
            setMode('set');
            router.refresh();
        } catch {
            setError(t('portfolio.cashBalance.saveError'));
        } finally {
            setPending(false);
        }
    }

    return (
        <Dialog open={open} onOpenChange={(next) => { if (next) setOpen(true); else close(); }}>
            <DialogTrigger asChild>
                <Button type="button" variant="outline" className="gap-2">
                    <Wallet aria-hidden="true" className="h-4 w-4" />
                    {t('portfolio.cashBalance.trigger')}
                </Button>
            </DialogTrigger>
            <DialogContent className="max-h-[90dvh] overflow-y-auto border-gray-700 bg-gray-900 text-gray-100 sm:max-w-md">
                <DialogHeader>
                    <DialogTitle>{t('portfolio.cashBalance.title')}</DialogTitle>
                    <DialogDescription className="text-gray-400">
                        {t('portfolio.cashBalance.description')}
                    </DialogDescription>
                </DialogHeader>
                <form onSubmit={submit} className="space-y-4" aria-busy={loading || pending}>
                    <div className="space-y-1.5">
                        <Label htmlFor="cash-currency" className="text-gray-300">{t('portfolio.cashBalance.currencyLabel')}</Label>
                        <select
                            id="cash-currency"
                            value={currency}
                            onChange={(event) => setCurrency(event.target.value)}
                            className="h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-100"
                        >
                            {currencies.map((code) => <option key={code} value={code}>{code}</option>)}
                        </select>
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="cash-mode" className="text-gray-300">{t('portfolio.cashBalance.modeLabel')}</Label>
                        <select
                            id="cash-mode"
                            value={mode}
                            onChange={(event) => setMode(event.target.value === 'add' ? 'add' : 'set')}
                            className="h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-2 text-base text-gray-100"
                        >
                            <option value="set">{t('portfolio.cashBalance.modeSet')}</option>
                            <option value="add">{t('portfolio.cashBalance.modeAdd')}</option>
                        </select>
                    </div>
                    {current ? (
                        <p className="rounded-lg bg-gray-800/60 p-3 text-sm text-gray-300">
                            {t('portfolio.cashBalance.currentBalance', {
                                amount: f.formatMoney(currentBalance, currency),
                                date: current.as_of ? f.formatDate(current.as_of) : t('common.na'),
                            })}
                        </p>
                    ) : null}
                    <div className="space-y-1.5">
                        <Label htmlFor="cash-amount" className="text-gray-300">
                            {t(mode === 'add' ? 'portfolio.cashBalance.addAmountLabel' : 'portfolio.cashBalance.amountLabel', { currency })}
                        </Label>
                        <Input
                            id="cash-amount"
                            ref={amountRef}
                            aria-invalid={amountInvalid || undefined}
                            aria-describedby={amountInvalid ? 'cash-error' : undefined}
                            inputMode="decimal"
                            value={amount}
                            onChange={(event) => { setAmount(event.target.value); setAmountInvalid(false); }}
                            placeholder="0,00"
                            className="border-gray-700 bg-gray-800 text-gray-100"
                            required
                        />
                        {mode === 'add' && finalBalance !== null ? (
                            <p className="text-xs text-gray-500">{t('portfolio.cashBalance.newBalance', {
                                amount: f.formatMoney(finalBalance, currency),
                            })}</p>
                        ) : null}
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="cash-date" className="text-gray-300">{t('portfolio.cashBalance.dateLabel')}</Label>
                        <Input
                            id="cash-date"
                            type="date"
                            value={asOf}
                            onChange={(event) => setAsOf(event.target.value)}
                            className="border-gray-700 bg-gray-800 text-gray-100"
                            required
                        />
                    </div>
                    <p className="text-xs leading-5 text-gray-500">{t('portfolio.cashBalance.hint')}</p>
                    {error ? (
                        <div className="flex flex-wrap items-center gap-2">
                            <p id="cash-error" role="alert" className="text-sm text-red-300">{error}</p>
                            {loadFailed ? (
                                <Button type="button" variant="outline" size="sm" onClick={() => setReloadKey((key) => key + 1)}>
                                    {t('common.actions.retry')}
                                </Button>
                            ) : null}
                        </div>
                    ) : null}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={close} disabled={pending}>
                            {t('common.actions.cancel')}
                        </Button>
                        <Button type="submit" disabled={pending || loading}>
                            {pending ? t('portfolio.cashBalance.saving') : t('portfolio.cashBalance.save')}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}

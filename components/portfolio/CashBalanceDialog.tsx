'use client';

import { useState } from 'react';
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
import { savePortfolioCash } from '@/lib/actions/portfolio.actions';
import { todayLocal } from '@/lib/format';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';

const CURRENCIES = ['EUR', 'USD', 'GBP', 'CHF', 'JPY', 'CAD', 'DKK', 'SEK', 'NOK', 'HKD'] as const;

/**
 * Foto manual del efectivo disponible por divisa. No crea una operación:
 * escribe el mismo saldo que usa el importador IBKR para que el resumen, el
 * riesgo y la previsión dejen de ignorar el dinero fuera de las posiciones.
 */
export default function CashBalanceDialog({ baseCurrency }: { baseCurrency: string }) {
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    const router = useRouter();
    const [open, setOpen] = useState(false);
    const [currency, setCurrency] = useState(baseCurrency || 'EUR');
    const [amount, setAmount] = useState('');
    const [asOf, setAsOf] = useState(todayLocal());
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const currencies = Array.from(new Set([baseCurrency, ...CURRENCIES]))
        .filter((code): code is string => Boolean(code && /^[A-Za-z]{3}$/.test(code)))
        .map((code) => code.toUpperCase());

    async function submit(event: React.FormEvent<HTMLFormElement>) {
        event.preventDefault();
        setError(null);
        const balance = parseLocalizedNumber(amount, locale);
        if (balance === null) {
            setError(t('portfolio.cashBalance.errorAmount'));
            return;
        }
        setPending(true);
        try {
            const result = await savePortfolioCash({ currency, balance, asOf });
            if (!result.ok) {
                setError(result.message);
                return;
            }
            toast.success(t('portfolio.cashBalance.saved', {
                amount: f.formatMoney(result.balance, result.currency),
            }));
            setOpen(false);
            setAmount('');
            router.refresh();
        } finally {
            setPending(false);
        }
    }

    return (
        <Dialog open={open} onOpenChange={setOpen}>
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
                <form onSubmit={submit} className="space-y-4">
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
                        <Label htmlFor="cash-amount" className="text-gray-300">{t('portfolio.cashBalance.amountLabel', { currency })}</Label>
                        <Input
                            id="cash-amount"
                            inputMode="decimal"
                            value={amount}
                            onChange={(event) => setAmount(event.target.value)}
                            placeholder="0,00"
                            className="border-gray-700 bg-gray-800 text-gray-100"
                            required
                        />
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
                    {error ? <p role="alert" className="text-sm text-red-300">{error}</p> : null}
                    <DialogFooter>
                        <Button type="button" variant="outline" onClick={() => setOpen(false)} disabled={pending}>
                            {t('common.actions.cancel')}
                        </Button>
                        <Button type="submit" disabled={pending}>
                            {pending ? t('portfolio.cashBalance.saving') : t('portfolio.cashBalance.save')}
                        </Button>
                    </DialogFooter>
                </form>
            </DialogContent>
        </Dialog>
    );
}

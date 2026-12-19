'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { PiggyBank } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { Button } from '@/components/ui/button';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { addPlanContribution } from '@/lib/actions/plan.actions';
import { todayLocal } from '@/lib/format';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import esPlan from '@/lib/i18n/messages/es/plan.json';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';

const CURRENCY_OPTIONS = ['EUR', 'USD', 'GBP', 'CHF', 'JPY'];

type ContributionErrorKey =
    | 'plan.contribution.errorDateMissing'
    | 'plan.contribution.errorDateFuture'
    | 'plan.contribution.errorAmountMin'
    | 'plan.contribution.errorAmountMax';
type PlanT = (key: ContributionErrorKey) => string;

/** t() de respaldo en es-ES para quien llame al validador fuera de React. */
const esFallbackT: PlanT = (key) => {
    const node = key.replace(/^plan\.contribution\./, '').split('.').reduce<unknown>(
        (acc, part) => (acc !== null && typeof acc === 'object' ? (acc as Record<string, unknown>)[part] : undefined),
        esPlan.contribution,
    );
    return typeof node === 'string' ? node : key;
};

type ContributionProblem = { field: 'date' | 'amount'; key: ContributionErrorKey };

/** Primer problema del formulario y el campo al que pertenece. */
function contributionProblem(input: { date: string; amount: number | null; today: string }): ContributionProblem | null {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(input.date)) return { field: 'date', key: 'plan.contribution.errorDateMissing' };
    if (input.date > input.today) return { field: 'date', key: 'plan.contribution.errorDateFuture' };
    if (input.amount === null || !Number.isFinite(input.amount) || input.amount < 0.01) {
        return { field: 'amount', key: 'plan.contribution.errorAmountMin' };
    }
    if (input.amount > 10_000_000) return { field: 'amount', key: 'plan.contribution.errorAmountMax' };
    return null;
}

/** Valida el formulario de aportación; devuelve el error traducido o null. */
export function contributionFormError(
    input: { date: string; amount: number | null; today: string },
    t: PlanT = esFallbackT,
): string | null {
    const problem = contributionProblem(input);
    return problem ? t(problem.key) : null;
}

/**
 * Registrar una aportación al plan. Sin esta vía la UI solo leía el historial:
 * «Aportaciones reales», «Desviación» y «En camino» nunca se podían rellenar.
 * Precarga la cuota del plan, su divisa (o la base) y la fecha de hoy.
 */
export default function PlanContributionDialog({
    defaultAmount,
    defaultCurrency,
    initiallyOpen = false,
}: {
    /** Abre el diálogo al montarse: lo usa PlanContributionButton al cargar el chunk tras el clic. */
    initiallyOpen?: boolean;
    defaultAmount?: number | null;
    defaultCurrency?: string | null;
}) {
    const router = useRouter();
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    const initialCurrency = (defaultCurrency ?? '').toUpperCase() || 'EUR';
    const [open, setOpen] = useState(initiallyOpen);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // Campo al que pertenece el error de validación (null: error de guardado).
    const [errorField, setErrorField] = useState<'date' | 'amount' | null>(null);
    const [date, setDate] = useState(() => todayLocal());
    const [amount, setAmount] = useState(() =>
        typeof defaultAmount === 'number' && defaultAmount > 0 ? f.formatNumberForInput(defaultAmount) : '',
    );
    const [currency, setCurrency] = useState(initialCurrency);
    const [note, setNote] = useState('');
    const [kind, setKind] = useState<'contribution' | 'withdrawal'>('contribution');
    const currencies = CURRENCY_OPTIONS.includes(initialCurrency) ? CURRENCY_OPTIONS : [initialCurrency, ...CURRENCY_OPTIONS];

    // Cerrar por cualquier vía (Cancelar, Esc, clic fuera, guardado) deja el
    // formulario sin marcas de error: reabrir no debe apuntar a un mensaje que ya no existe.
    const closeDialog = () => {
        setOpen(false);
        setError(null);
        setErrorField(null);
    };

    const handleSubmit = async (event: React.FormEvent) => {
        event.preventDefault();
        const parsed = parseLocalizedNumber(amount, locale);
        const problem = contributionProblem({ date, amount: parsed, today: todayLocal() });
        if (problem) {
            setError(t(problem.key));
            setErrorField(problem.field);
            document.getElementById(`contribution-${problem.field}`)?.focus();
            return;
        }
        setError(null);
        setErrorField(null);
        setPending(true);
        try {
            const result = await addPlanContribution({ date, amount: parsed as number, currency, note: note.trim(), kind });
            if (!result.ok) {
                // El aviso de la acción de servidor llega en castellano; se muestra en el idioma de la interfaz.
                setError(t('plan.contribution.saveFailed'));
                return;
            }
            toast.success(t(kind === 'withdrawal' ? 'plan.contribution.savedWithdrawalToast' : 'plan.contribution.savedToast'));
            closeDialog();
            setNote('');
            router.refresh();
        } catch {
            setError(t('plan.contribution.saveFailed'));
        } finally {
            setPending(false);
        }
    };

    return (
        <Dialog open={open} onOpenChange={(next) => { if (next) setOpen(true); else closeDialog(); }}>
            <DialogTrigger asChild>
                {/* h-auto + whitespace-normal: «Registrar aportación» en nowrap medía
                    ~213px de min-content y, dentro del EmptyState (p-8) de RecordList,
                    desbordaba /plan a 320px (pista del grid 327px, medido en prod
                    18-nov-2026). Romper el texto en dos líneas mantiene min-h 44px. */}
                <Button type="button" className="h-auto min-h-[44px] gap-2 whitespace-normal py-2 text-center">
                    <PiggyBank className="h-4 w-4" aria-hidden="true" />
                    {t('plan.contribution.trigger')}
                </Button>
            </DialogTrigger>
            <DialogContent className="border-gray-700 bg-gray-900 text-gray-100 sm:max-w-md max-h-[90dvh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle>{t('plan.contribution.title')}</DialogTitle>
                    <DialogDescription className="text-gray-400">
                        {t('plan.contribution.description')}
                    </DialogDescription>
                </DialogHeader>
                <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                    <fieldset className="space-y-1.5">
                        <legend className="text-sm text-gray-300">{t('plan.contribution.kindLabel')}</legend>
                        <div className="flex gap-2">
                            {(['contribution', 'withdrawal'] as const).map((option) => (
                                <label key={option}
                                    className="flex min-h-11 flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg border border-gray-700 px-3 text-sm text-gray-100 has-checked:border-teal-500 has-checked:bg-teal-950">
                                    <input type="radio" name="contribution-kind" value={option} checked={kind === option}
                                        onChange={() => setKind(option)} className="size-4 accent-teal-400" />
                                    {t(option === 'withdrawal' ? 'plan.contribution.kindWithdrawal' : 'plan.contribution.kindContribution')}
                                </label>
                            ))}
                        </div>
                    </fieldset>
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="space-y-1.5">
                            <Label htmlFor="contribution-date" className="text-gray-300">{t('plan.contribution.dateLabel')}</Label>
                            <Input className="max-sm:min-h-11" id="contribution-date" aria-invalid={errorField === 'date' || undefined} aria-describedby={errorField === 'date' ? 'contribution-error' : undefined} type="date" value={date} max={todayLocal()} onChange={(e) => setDate(e.target.value)} />
                        </div>
                        <div className="space-y-1.5">
                            <Label htmlFor="contribution-amount" className="text-gray-300">{t('plan.contribution.amountLabel')}</Label>
                            <Input className="max-sm:min-h-11" id="contribution-amount" aria-invalid={errorField === 'amount' || undefined} aria-describedby={errorField === 'amount' ? 'contribution-error' : undefined} inputMode="decimal" autoComplete="off" placeholder={t('plan.contribution.amountPlaceholder')} value={amount} onChange={(e) => setAmount(e.target.value)} />
                        </div>
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="contribution-currency" className="text-gray-300">{t('plan.contribution.currencyLabel')}</Label>
                        <select
                            id="contribution-currency"
                            className="h-11 w-full rounded-md border border-gray-700 bg-gray-800 px-3 text-base text-gray-100 sm:text-sm"
                            value={currency}
                            onChange={(e) => setCurrency(e.target.value)}
                        >
                            {currencies.map((code) => <option key={code} value={code}>{code}</option>)}
                        </select>
                    </div>
                    <div className="space-y-1.5">
                        <Label htmlFor="contribution-note" className="text-gray-300">{t('plan.contribution.noteLabel')}</Label>
                        <Input className="max-sm:min-h-11" id="contribution-note" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t('plan.contribution.notePlaceholder')} />
                    </div>
                    {error ? <p id="contribution-error" role="alert" className="text-sm text-red-400">{error}</p> : null}
                    <div className="flex justify-end gap-2">
                        <Button type="button" variant="outline" onClick={closeDialog}>{t('plan.contribution.cancel')}</Button>
                        <Button type="submit" disabled={pending}>{pending ? t('plan.contribution.saving') : t('plan.contribution.save')}</Button>
                    </div>
                </form>
            </DialogContent>
        </Dialog>
    );
}

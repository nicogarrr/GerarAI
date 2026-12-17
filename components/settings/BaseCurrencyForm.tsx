'use client';

import { useEffect, useRef, useState } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { DisabledButton } from '@/components/ui/disabled-button';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import {
    savePortfolioBaseCurrency,
    type PortfolioCurrencySettings,
} from '@/lib/actions/portfolio-settings.actions';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';

// Divisas con tipo de referencia diario del BCE.
const CURRENCIES = [
    { value: 'EUR', name: 'settings.currency.names.EUR' },
    { value: 'USD', name: 'settings.currency.names.USD' },
    { value: 'GBP', name: 'settings.currency.names.GBP' },
    { value: 'CHF', name: 'settings.currency.names.CHF' },
    { value: 'JPY', name: 'settings.currency.names.JPY' },
    { value: 'CAD', name: 'settings.currency.names.CAD' },
    { value: 'DKK', name: 'settings.currency.names.DKK' },
    { value: 'SEK', name: 'settings.currency.names.SEK' },
    { value: 'NOK', name: 'settings.currency.names.NOK' },
    { value: 'HKD', name: 'settings.currency.names.HKD' },
] as const;

export default function BaseCurrencyForm({ initial }: { initial: PortfolioCurrencySettings }) {
    const initialCurrency = (initial.base_currency || 'EUR').toUpperCase();
    const [saved, setSaved] = useState(initialCurrency);
    const [currency, setCurrency] = useState(initialCurrency);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const alertRef = useRef<HTMLParagraphElement>(null);
    const locale = useLocale();
    // Reintentar desde el toast debe guardar la divisa actual, no la del
    // render que falló (el usuario pudo cambiarla entre el fallo y Reintentar).
    const saveRef = useRef<() => Promise<void>>(async () => {});
    const known = CURRENCIES.some((option) => option.value === currency);
    const fx = initial.fx_source;
    const fxSource = fx?.source?.trim();
    const fxDate = fx?.latest_rate_date;
    const t = useT();
    const { formatDate } = useFormat();

    // El fallo de guardado no es del select: el foco va a la alerta.
    useEffect(() => {
        if (error) alertRef.current?.focus();
    }, [error]);

    const save = async () => {
        // El Reintentar del toast puede llegar con un guardado en curso.
        if (saving) return;
        setError(null);
        setSaving(true);
        try {
            const result = await savePortfolioBaseCurrency(currency);
            setSaved(result.base_currency);
            toast.success(t('settings.currency.saved', { currency: result.base_currency }));
        } catch (cause) {
            // Aviso persistente siempre; el toast solo cuando aporta una acción (Reintentar/Recargar) o es informativo.
            setError(getFriendlyErrorMessage(cause, { locale }));
            const kind = classifyError(cause);
            if (kind === 'offline' || kind === 'rate_limited' || kind === 'stale' || kind === 'duplicate') showErrorToast(cause, { onRetry: () => void saveRef.current() });
        } finally {
            setSaving(false);
        }
    };
    useEffect(() => {
        saveRef.current = save;
    });

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end gap-3">
                <label className="flex min-w-0 max-w-full flex-col gap-1 text-sm text-chrome-ink">
                    {t('settings.currency.label')}
                    <Select value={currency} onValueChange={(value) => { setCurrency(value); setError(null); }}>
                        <SelectTrigger className="w-64 data-[size=default]:h-11" aria-label={t('settings.currency.label')}>
                            <SelectValue placeholder="EUR" />
                        </SelectTrigger>
                        <SelectContent>
                            {!known ? <SelectItem value={currency}>{currency}</SelectItem> : null}
                            {CURRENCIES.map((option) => (
                                <SelectItem key={option.value} value={option.value}>{option.value} · {t(option.name)}</SelectItem>
                            ))}
                        </SelectContent>
                    </Select>
                </label>
                <DisabledButton
                    reason={!saving && currency === saved ? t('settings.currency.saveUnchanged') : undefined}
                    reasonClassName="text-foreground"
                    disabled={saving}
                    aria-busy={saving || undefined}
                    onClick={save}
                    type="button"
                >
                    {saving ? t('settings.common.saving') : t('settings.common.save')}
                </DisabledButton>
            </div>
            {error ? <p id="base-currency-error" role="alert" tabIndex={-1} ref={alertRef} className="text-xs text-foreground">{error}</p> : null}
            <details className="text-xs text-foreground">
                <summary className="min-h-11 cursor-pointer py-3 text-accent-ink">{t('settings.currency.howTitle')}</summary>
                <p className="pb-2 leading-relaxed">
                {t('settings.currency.howBody')}
                </p>
            </details>
            <p className="text-xs text-muted-foreground">
                {fxSource && fxDate
                    ? t('settings.currency.fxLatestRecord', { source: fxSource, date: formatDate(fxDate) })
                    : fxSource || fxDate
                        ? t('settings.currency.fxMetadataUnavailable')
                        : t('settings.currency.fxNone')}
            </p>
        </div>
    );
}

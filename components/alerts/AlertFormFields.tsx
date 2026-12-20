'use client';

import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { getAlertTickerQuote, type AlertTickerQuote, type AlertType, type CreateAlertInput } from '@/lib/actions/alerts.actions';
import { ALERT_SEVERITIES, normalizeAlertSeverity, type AlertSeverity } from '@/lib/alerts/severity';
import { useFormat, useT } from '@/lib/i18n/client';

const ALERT_SYMBOL_PATTERN = /^[A-Z0-9.\-]{1,20}$/;

function optionalAction<T>(getter: () => T): T | undefined {
    try {
        const fn = getter();
        return typeof fn === 'function' ? fn : undefined;
    } catch {
        return undefined;
    }
}

/**
 * Campos del formulario que comparten el alta y la edición (símbolo, tipo,
 * operador, umbral y prioridad).
 */
export function AlertFormFields({
    ids,
    value,
    onChange,
    onQuoteChange,
}: {
    ids: { symbol: string; type: string; operator: string; value: string; severity: string };
    value: CreateAlertInput;
    onChange: (next: CreateAlertInput) => void;
    onQuoteChange?: (symbol: string, quote: AlertTickerQuote | null, checked: boolean) => void;
}) {
    const ti = useT();
    const f = useFormat();
    const [quoteState, setQuoteState] = useState<{
        symbol: string;
        loading: boolean;
        quote: AlertTickerQuote | null;
    }>({ symbol: '', loading: false, quote: null });
    const [quoteRetry, setQuoteRetry] = useState(0);
    const onQuoteChangeRef = useRef(onQuoteChange);
    useEffect(() => { onQuoteChangeRef.current = onQuoteChange; });

    const cleanSymbol = value.symbol.trim().toUpperCase();
    const validSymbol = ALERT_SYMBOL_PATTERN.test(cleanSymbol);

    useEffect(() => {
        const fetchQuote = optionalAction(() => getAlertTickerQuote);
        if (!validSymbol || !fetchQuote) return;
        let cancelled = false;
        const timer = setTimeout(() => {
            setQuoteState({ symbol: cleanSymbol, loading: true, quote: null });
            Promise.resolve(fetchQuote(cleanSymbol))
                .then((result) => {
                    if (cancelled) return;
                    setQuoteState({ symbol: cleanSymbol, loading: false, quote: result ?? null });
                })
                .catch(() => {
                    if (cancelled) return;
                    setQuoteState({ symbol: cleanSymbol, loading: false, quote: null });
                });
        }, 180);
        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [cleanSymbol, validSymbol, quoteRetry]);

    const currentQuote = validSymbol && quoteState.symbol === cleanSymbol ? quoteState.quote : null;
    const quoteLoading = validSymbol && quoteState.symbol === cleanSymbol && quoteState.loading;
    const quoteChecked = validSymbol && quoteState.symbol === cleanSymbol && !quoteState.loading;
    useEffect(() => {
        onQuoteChangeRef.current?.(cleanSymbol, currentQuote, quoteChecked);
    }, [cleanSymbol, currentQuote, quoteChecked]);

    const alertTypeLabels: Record<AlertType, string> = {
        price_above: ti('alerts.types.priceAbove'),
        price_below: ti('alerts.types.priceBelow'),
        price_change: ti('alerts.types.priceChange'),
        news: ti('alerts.types.news'),
        earnings: ti('alerts.types.earnings'),
    };
    return (
        <>
            <div>
                <Label htmlFor={ids.symbol} className="text-gray-300">{ti('alerts.form.symbol')}</Label>
                <TickerSearchInput
                    id={ids.symbol}
                    value={value.symbol}
                    onValueChange={(symbol) => onChange({ ...value, symbol: symbol.toUpperCase() })}
                    onSelect={(stock) => onChange({ ...value, symbol: stock.symbol.toUpperCase() })}
                    placeholder="AAPL"
                    ariaLabel={ti('alerts.form.symbol')}
                    className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm w-full"
                />
                {validSymbol && (value.type === 'price_above' || value.type === 'price_below' || value.type === 'price_change') ? (
                    quoteLoading ? (
                        <p className="mt-1.5 text-sm text-gray-300">{ti('alerts.form.currentPriceLoading')}</p>
                    ) : currentQuote ? (
                        <p className="mt-1.5 text-base text-gray-200 tabular-nums">
                            {ti('alerts.form.currentPriceLabel', {
                                price: f.formatNumber(currentQuote.price, { maximumFractionDigits: 4 }) + (currentQuote.currency ? ` ${currentQuote.currency}` : ''),
                            })}
                            {currentQuote.tradingDate ? (
                                <span className="text-sm text-gray-400"> · {ti('researchShared.sessionDate', { date: f.formatMarketDate(currentQuote.tradingDate) })}</span>
                            ) : null}
                        </p>
                    ) : quoteChecked ? (
                        <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-gray-400">
                            {ti('alerts.form.currentPriceUnavailable')}
                            <Button type="button" variant="outline" size="sm"
                                onClick={() => setQuoteRetry((retry) => retry + 1)}
                                className="min-h-[44px] px-3 text-sm">
                                {ti('alerts.form.retryQuote')}
                            </Button>
                        </p>
                    ) : null
                ) : null}
            </div>
            <div>
                <Label htmlFor={ids.type} className="text-gray-300">{ti('alerts.form.type')}</Label>
                <Select
                    value={value.type}
                    onValueChange={(type: AlertType) =>
                        onChange({
                            ...value,
                            type,
                            condition: {
                                ...value.condition,
                                operator:
                                    type === 'price_above'
                                        ? '>'
                                        : type === 'price_below'
                                          ? '<'
                                          : value.condition.operator,
                            },
                        })
                    }
                >
                    <SelectTrigger id={ids.type} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent className="bg-surface-2 border-gray-600">
                        {Object.entries(alertTypeLabels).map(([option, label]) => (
                            <SelectItem key={option} value={option}>{label}</SelectItem>
                        ))}
                    </SelectContent>
                </Select>
            </div>
            <div>
                <Label htmlFor={ids.severity} className="text-gray-300">{ti('alerts.form.severity')}</Label>
                <Select
                    value={normalizeAlertSeverity(value.severity)}
                    onValueChange={(severity: AlertSeverity) => onChange({ ...value, severity })}
                >
                    <SelectTrigger id={ids.severity} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent className="bg-surface-2 border-gray-600">
                        {ALERT_SEVERITIES.map((severity) => (
                            <SelectItem key={severity} value={severity}>
                                {ti(severity === 'critical'
                                    ? 'alerts.triggered.groupSeverityCritical'
                                    : severity === 'high'
                                      ? 'alerts.triggered.groupSeverityHigh'
                                      : severity === 'medium'
                                        ? 'alerts.triggered.groupSeverityMedium'
                                        : 'alerts.triggered.groupSeverityLow')}
                            </SelectItem>
                        ))}
                    </SelectContent>
                </Select>
                <p className="mt-1 text-sm text-gray-400">{ti('alerts.form.severityNote')}</p>
            </div>
            {(value.type === 'price_above' || value.type === 'price_below' || value.type === 'price_change') && (
                <>
                    {value.type === 'price_change' && (
                        <div>
                            <Label htmlFor={ids.operator} className="text-gray-300">{ti('alerts.form.operator')}</Label>
                            <Select
                                value={value.condition.operator === '<' ? '<' : '>'}
                                onValueChange={(operator: CreateAlertInput['condition']['operator']) =>
                                    onChange({ ...value, condition: { ...value.condition, operator } })
                                }
                            >
                                <SelectTrigger id={ids.operator} className="bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent className="bg-surface-2 border-gray-600">
                                    <SelectItem value=">">{ti('alerts.form.operatorGt')}</SelectItem>
                                    <SelectItem value="<">{ti('alerts.form.operatorLt')}</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                    )}
                    <div>
                        <Label htmlFor={ids.value} className="text-gray-300">
                            {value.type === 'price_change' ? ti('alerts.form.valuePercent') : ti('alerts.form.valuePrice')}
                        </Label>
                        <Input
                            id={ids.value}
                            type="text"
                            inputMode="decimal"
                            value={String(value.condition.value)}
                            onChange={(event) =>
                                onChange({ ...value, condition: { ...value.condition, value: event.target.value } })
                            }
                            placeholder={value.type === 'price_change' ? ti('alerts.form.percentPlaceholder') : ti('alerts.form.pricePlaceholder')}
                            className="bg-surface-2 border-gray-600 text-gray-100 tabular-nums h-11 text-base sm:h-9 sm:text-sm"
                        />
                        {(value.type === 'price_above' || value.type === 'price_below') && currentQuote ? (
                            <div className="mt-2 flex flex-wrap gap-1.5">
                                {([-10, -5, 5, 10] as const).map((pct) => {
                                    const label = (pct > 0 ? '+' : '') + String(pct) + '%';
                                    const computed = currentQuote.price * (1 + pct / 100);
                                    const formatted = f.formatNumber(computed, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
                                    return (
                                        <Button
                                            key={pct}
                                            type="button"
                                            variant="outline"
                                            size="sm"
                                            aria-label={ti('alerts.form.offsetAria', { offset: label })}
                                            onClick={() =>
                                                onChange({
                                                    ...value,
                                                    type: pct < 0 ? 'price_below' : 'price_above',
                                                    condition: { ...value.condition, value: formatted },
                                                })
                                            }
                                            className="min-h-[44px] px-3 text-sm tabular-nums"
                                        >
                                            {label}
                                        </Button>
                                    );
                                })}
                            </div>
                        ) : null}
                        {value.type !== 'price_change' ? (
                            <p className="mt-1 text-sm text-gray-400">
                                {ti('alerts.form.thresholdNote')}
                            </p>
                        ) : null}
                    </div>
                </>
            )}
        </>
    );
}

'use client';

import { useCallback, useId, useRef, useState, useTransition } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { AdvancedDetail } from '@/components/ui/experience-mode';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { parseLocalizedNumber } from '@/lib/i18n/parse-number';
import {
    createPersonalFinanceEntry,
    deletePersonalFinanceEntry,
    getPersonalFinance,
    savePersonalFinanceSettings,
    updatePersonalFinanceEntry,
} from '@/lib/actions/personal-finance.actions';
import {
    validateEntry,
    validateSettings,
    windowRange,
    type EntryInput,
    type PersonalFinanceData,
    type PersonalFinanceEntry,
    type PersonalFinanceWindow,
    type SettingsInput,
} from '@/lib/plan/personal-finance';
import { PersonalFinanceSankey } from '@/components/plan/PersonalFinanceSankey';

const WINDOWS: Exclude<PersonalFinanceWindow, 'custom'>[] = ['1m', '3m', '6m', '12m', 'ytd'];
const CURRENCIES = ['EUR', 'USD', 'GBP'];

function todayIso(): string {
    const now = new Date();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${now.getFullYear()}-${m}-${d}`;
}

function amountText(value: number | null): string {
    return value === null ? '' : String(value).replace('.', ',');
}

export default function PersonalFinanceView({
    initialData,
    initialWindow = '6m',
    initialRange,
}: {
    initialData: PersonalFinanceData | null;
    initialWindow?: Exclude<PersonalFinanceWindow, 'custom'>;
    initialRange?: ReturnType<typeof windowRange>;
}) {
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    const uid = useId();
    const [window_, setWindow] = useState<PersonalFinanceWindow>(initialWindow);
    const [range, setRange] = useState(() => initialRange ?? windowRange(initialWindow));
    const [loaded, setLoaded] = useState(() => initialData ? { data: initialData, range } : null);
    const data = loaded?.data ?? null;
    const hasSelectedRange = loaded?.range.from === range.from && loaded?.range.to === range.to;
    const [customFrom, setCustomFrom] = useState(range.from);
    const [customTo, setCustomTo] = useState(range.to);
    const [loadFailed, setLoadFailed] = useState(initialData === null);
    const [pending, setPending] = useState(false);
    const selectedRange = useRef(range);
    const latestRequest = useRef(0);

    const reload = useCallback(async (nextRange: ReturnType<typeof windowRange>) => {
        const request = ++latestRequest.current;
        setPending(true);
        try {
            const result = await getPersonalFinance(nextRange.from, nextRange.to);
            if (request !== latestRequest.current) return;
            if (result.ok) setLoaded({ data: result.data, range: nextRange });
            setLoadFailed(!result.ok);
        } catch {
            if (request === latestRequest.current) setLoadFailed(true);
        } finally {
            if (request === latestRequest.current) setPending(false);
        }
    }, []);

    const selectRange = (nextRange: ReturnType<typeof windowRange>) => {
        selectedRange.current = nextRange;
        setRange(nextRange);
        void reload(nextRange);
    };

    const chooseWindow = (next: Exclude<PersonalFinanceWindow, 'custom'>) => {
        setWindow(next);
        selectRange(windowRange(next));
    };

    const applyCustom = () => {
        if (!customFrom || !customTo || customFrom > customTo) return;
        setWindow('custom');
        selectRange({ from: customFrom, to: customTo });
    };

    // Una mutación puede terminar tras cambiar de periodo: releer el filtro
    // vigente aquí, no el que tenía el formulario al iniciar la operación.
    const refresh = useCallback(() => { void reload(selectedRange.current); }, [reload]);

    if (!data) {
        return (
            <Card>
                <CardContent className="flex flex-wrap items-center gap-3 pt-6">
                    <p role="alert" className="text-sm text-gray-200">
                        {t('plan.personalFinance.loadError')}
                    </p>
                    <Button type="button" variant="outline" disabled={pending} onClick={refresh}>
                        {pending ? t('plan.personalFinance.loading') : t('plan.personalFinance.retry')}
                    </Button>
                </CardContent>
            </Card>
        );
    }

    const { summary, settings } = data;
    const currency = summary.currency || settings.currency;
    // null del backend (sin FX / sin saldo) se pinta «—», nunca 0 ni derivado.
    const money = (value: number | null) =>
        value === null ? '—' : f.formatMoney(value, currency);
    const capacity = pending || loadFailed ? null : summary.capacity;
    const shortfall = capacity?.month.available != null && summary.shortfall !== null && summary.shortfall > 0
        ? summary.shortfall
        : null;

    return (
        <div className="grid min-w-0 gap-6">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
                <span id={`${uid}-window`} className="text-sm text-gray-400">
                    {t('plan.personalFinance.window.label')}
                </span>
                <div role="group" aria-labelledby={`${uid}-window`} className="flex flex-wrap gap-1.5">
                    {WINDOWS.map((w) => (
                        <Button
                            key={w}
                            type="button"
                            size="sm"
                            variant={window_ === w ? 'default' : 'outline'}
                            aria-pressed={window_ === w}
                            disabled={pending}
                            onClick={() => chooseWindow(w)}
                            className="min-h-11"
                        >
                            {t(`plan.personalFinance.window.${w}`)}
                        </Button>
                    ))}
                    <Button
                        type="button"
                        size="sm"
                        variant={window_ === 'custom' ? 'default' : 'outline'}
                        aria-pressed={window_ === 'custom'}
                        disabled={pending}
                        onClick={() => setWindow('custom')}
                        className="min-h-11"
                    >
                        {t('plan.personalFinance.window.custom')}
                    </Button>
                </div>
                {pending ? (
                    <span role="status" className="text-sm text-gray-400">
                        {t('plan.personalFinance.loading')}
                    </span>
                ) : null}
            </div>

            {hasSelectedRange && !pending && !loadFailed && (
                <p className="text-sm text-gray-300">
                    {t('plan.personalFinance.window.shownRange')}{' '}
                    <time dateTime={range.from}>{f.formatUserDate(range.from)}</time>
                    {' – '}
                    <time dateTime={range.to}>{f.formatUserDate(range.to)}</time>
                    {'. '}{t('plan.personalFinance.window.capacityIndependent')}
                </p>
            )}

            {window_ === 'custom' ? (
                <div className="flex flex-wrap items-end gap-3">
                    <div className="grid gap-1.5">
                        <Label htmlFor={`${uid}-from`}>{t('plan.personalFinance.window.from')}</Label>
                        <Input id={`${uid}-from`} type="date" value={customFrom} max={customTo}
                            onChange={(e) => setCustomFrom(e.target.value)} className="min-h-11" />
                    </div>
                    <div className="grid gap-1.5">
                        <Label htmlFor={`${uid}-to`}>{t('plan.personalFinance.window.to')}</Label>
                        <Input id={`${uid}-to`} type="date" value={customTo} min={customFrom}
                            onChange={(e) => setCustomTo(e.target.value)} className="min-h-11" />
                    </div>
                    <Button type="button" disabled={pending || !customFrom || !customTo || customFrom > customTo}
                        onClick={applyCustom} className="min-h-11">
                        {t('plan.personalFinance.window.apply')}
                    </Button>
                </div>
            ) : null}

            {loadFailed ? (
                <p role="alert" className="text-sm text-rose-300">
                    {t('plan.personalFinance.loadError')}{' '}
                    <button type="button" disabled={pending} onClick={refresh} className="min-h-11 font-medium underline disabled:opacity-60">
                        {t('plan.personalFinance.retry')}
                    </button>
                </p>
            ) : null}

            {!summary.capacity && !pending && !loadFailed && (
                <p className="text-sm text-gray-300">{t('plan.personalFinance.summary.missingCapacity')}</p>
            )}

            <section aria-label={t('plan.personalFinance.summary.available')} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {(['week', 'month'] as const).map((span) => {
                    const horizon = capacity?.[span];
                    return <div key={span} className="min-w-0 rounded-xl border border-teal-800/60 bg-surface-1 p-4">
                        <p className="flex items-center gap-1 text-sm text-gray-300">
                            {t(span === 'week' ? 'plan.personalFinance.summary.week' : 'plan.personalFinance.summary.month')}
                            {span === 'week' && <InfoTip label={t('plan.personalFinance.title')}><p>{t('plan.personalFinance.info')}</p></InfoTip>}
                        </p>
                        <p className="mt-1 break-words text-2xl font-bold tabular-nums text-gray-100" data-private-amount={horizon?.available != null || undefined}>
                            {horizon?.available == null ? t('plan.personalFinance.summary.unavailable') : money(horizon.available)}
                        </p>
                        {horizon && <p className="mt-1 text-xs text-gray-300">
                            {t('plan.personalFinance.summary.until', { date: f.formatUserDate(horizon.end) })}
                        </p>}
                        {horizon?.pendingExpenses != null && <p className="mt-1 text-xs text-gray-300" data-private-amount>
                            {t('plan.personalFinance.summary.reserve', { amount: money(horizon.pendingExpenses) })}
                        </p>}
                    </div>;
                })}
                <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                    <p className="text-sm text-gray-400">{t('plan.personalFinance.summary.pending')}</p>
                    <p className="mt-1 text-2xl font-semibold tabular-nums text-gray-100">
                        {money(summary.planPendingCurrentPeriod)}
                    </p>
                </div>
                <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                    <p className="text-sm text-gray-400">{t('plan.personalFinance.summary.cushionTarget')}</p>
                    <p className="mt-1 text-2xl font-semibold tabular-nums text-gray-100">
                        {money(summary.cushionTarget)}
                    </p>
                </div>
            </section>
            {capacity && !capacity.reviewed && <p className="text-sm text-gray-300">{t('plan.personalFinance.summary.needsReview')}</p>}
            {capacity?.reviewed && (capacity.week.pendingExpenses === null || capacity.month.pendingExpenses === null) && (
                <p className="text-sm text-gray-300">{t('plan.personalFinance.summary.mixedCurrency')}</p>
            )}
            {shortfall !== null ? (
                <p role="alert" className="rounded-xl border border-amber-800/60 bg-surface-1 px-4 py-3 text-sm text-amber-200">
                    {t('plan.personalFinance.summary.shortfall', {
                        amount: f.formatMoney(shortfall, currency),
                    })}
                </p>
            ) : null}
            {/* La explicación vive en la única (i) de la tarjeta de
                disponibilidad; repetirla aquí como nota visible la
                duplicaba palabra por palabra en nivel Simple. */}

            <SettingsForm
                key={`${settings.cashOutsideBroker}-${settings.essentialMonthlyExpenses}-${settings.cushionMonths}-${settings.balanceAsOf}-${settings.currency}-${settings.pendingReviewed}`}
                settings={settings}
                currentDate={summary.capacity?.today ?? null}
                locale={locale}
                onSaved={refresh}
            />

            {/* No atribuir el flujo ni los movimientos guardados a un rango
                distinto que todavía no ha respondido o acaba de fallar. */}
            {hasSelectedRange ? (
                <>
                    <Card>
                        <CardHeader className="pb-3">
                            <CardTitle as="h2" className="text-lg text-gray-100">
                                {t('plan.personalFinance.flows.title')}
                            </CardTitle>
                        </CardHeader>
                        <CardContent>
                            <PersonalFinanceSankey income={summary.income} withdrawals={data.withdrawalsFlow} deficit={data.deficitFlow} flows={data.flows} currency={currency} />
                        </CardContent>
                    </Card>

                    <AdvancedDetail title={t('plan.personalFinance.monthly.title')}>
                        <MonthlyTable data={data} currency={currency} />
                    </AdvancedDetail>

                    <EntriesSection entries={data.entries} currency={currency} locale={locale} canMarkPending={!!summary.capacity} range={range} onChanged={refresh} />
                </>
            ) : null}
        </div>
    );
}

function MonthlyTable({ data, currency }: { data: PersonalFinanceData; currency: string }) {
    const t = useT();
    const f = useFormat();
    const locale = useLocale();
    if (data.monthly.length === 0) {
        return <p className="py-3 text-sm text-gray-400">{t('plan.personalFinance.monthly.empty')}</p>;
    }
    const monthLabel = (month: string) => {
        const date = new Date(`${month}-01T00:00:00Z`);
        return Number.isNaN(date.getTime())
            ? month
            : new Intl.DateTimeFormat(locale === 'en' ? 'en-US' : 'es-ES', {
                month: 'short', year: 'numeric', timeZone: 'UTC',
            }).format(date);
    };
    const columns = ['income', 'expenses', 'savings', 'contributions', 'net'] as const;
    return (
        <div className="min-w-0 py-2">
            {/* Escritorio: tabla */}
            <table className="hidden w-full text-sm sm:table">
                <caption className="sr-only">{t('plan.personalFinance.monthly.title')}</caption>
                <thead>
                    <tr className="border-b border-gray-800 text-left text-gray-400">
                        <th scope="col" className="py-2 pr-2 font-medium">{t('plan.personalFinance.monthly.month')}</th>
                        {columns.map((col) => (
                            <th key={col} scope="col" className="py-2 pr-2 text-right font-medium">
                                {t(`plan.personalFinance.monthly.${col}`)}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {data.monthly.map((row) => (
                        <tr key={row.month} className="border-b border-gray-800/60 text-gray-200">
                            <th scope="row" className="py-2 pr-2 text-left font-medium capitalize">
                                {monthLabel(row.month)}
                            </th>
                            {columns.map((col) => (
                                <td key={col} className="py-2 pr-2 text-right tabular-nums">
                                    {row[col] === null ? '—' : f.formatMoney(row[col], currency)}
                                </td>
                            ))}
                        </tr>
                    ))}
                </tbody>
            </table>
            {/* Móvil: filas apiladas, sin scroll horizontal */}
            <ul className="grid gap-3 sm:hidden">
                {data.monthly.map((row) => (
                    <li key={row.month} className="rounded-lg border border-gray-800 p-3">
                        <p className="font-medium capitalize text-gray-100">{monthLabel(row.month)}</p>
                        <dl className="mt-2 grid grid-cols-1 gap-x-3 gap-y-1 text-sm min-[420px]:grid-cols-2">
                            {columns.map((col) => (
                                <div key={col} className="flex items-baseline justify-between gap-2">
                                    <dt className="text-gray-400">{t(`plan.personalFinance.monthly.${col}`)}</dt>
                                    <dd className="whitespace-nowrap tabular-nums text-gray-100">{row[col] === null ? '—' : f.formatMoney(row[col], currency)}</dd>
                                </div>
                            ))}
                        </dl>
                    </li>
                ))}
            </ul>
        </div>
    );
}

function SettingsForm({
    settings,
    currentDate,
    locale,
    onSaved,
}: {
    settings: PersonalFinanceData['settings'];
    currentDate: string | null;
    locale: string;
    onSaved: () => void;
}) {
    const t = useT();
    const uid = useId();
    const [cash, setCash] = useState(amountText(settings.cashOutsideBroker));
    const [essential, setEssential] = useState(amountText(settings.essentialMonthlyExpenses));
    const [cushion, setCushion] = useState(settings.cushionMonths?.toString() ?? '');
    const [balanceDate, setBalanceDate] = useState(settings.balanceAsOf ?? currentDate ?? todayIso());
    const [confirmToday, setConfirmToday] = useState(false);
    const [pendingReviewed, setPendingReviewed] = useState(false);
    const [currency, setCurrency] = useState(settings.currency || 'EUR');
    const [error, setError] = useState<string | null>(null);
    const [saved, setSaved] = useState(false);
    const [saving, startSaving] = useTransition();
    const firstErrorRef = useRef<HTMLParagraphElement>(null);

    const parse = (value: string): number | null =>
        value.trim() ? parseLocalizedNumber(value, locale) : null;

    const submit = (event: React.FormEvent) => {
        event.preventDefault();
        setSaved(false);
        const input: SettingsInput = {
            cashOutsideBroker: parse(cash) ?? Number.NaN,
            essentialMonthlyExpenses: parse(essential) ?? Number.NaN,
            cushionMonths: cushion === '' ? Number.NaN : Number(cushion),
            balanceAsOf: confirmToday && currentDate ? currentDate : balanceDate,
            ...(currentDate ? { pendingReviewed: confirmToday && pendingReviewed } : {}),
            currency,
        };
        const field = validateSettings(input);
        if (field) {
            const key = ({
                cash: 'plan.personalFinance.settings.errorCash',
                essential: 'plan.personalFinance.settings.errorEssential',
                cushion: 'plan.personalFinance.settings.errorCushion',
                date: 'plan.personalFinance.settings.errorDate',
                currency: 'plan.personalFinance.settings.error',
            } as const)[field];
            setError(t(key));
            requestAnimationFrame(() => firstErrorRef.current?.focus());
            return;
        }
        setError(null);
        startSaving(async () => {
            const result = await savePersonalFinanceSettings(input);
            if (result.ok) {
                setSaved(true);
                onSaved();
            } else {
                setError(t('plan.personalFinance.settings.error'));
            }
        });
    };

    const fieldClass = 'grid min-w-0 gap-1.5';
    return (
        <Card>
            <CardHeader className="pb-3">
                <CardTitle as="h2" className="text-lg text-gray-100">
                    {t('plan.personalFinance.settings.title')}
                </CardTitle>
            </CardHeader>
            <CardContent>
                <form onSubmit={submit} noValidate className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    <div className={fieldClass}>
                        <Label htmlFor={`${uid}-cash`}>{t('plan.personalFinance.settings.cash')}</Label>
                        <Input id={`${uid}-cash`} inputMode="decimal" autoComplete="off"
                            value={cash} onChange={(e) => setCash(e.target.value)} className="min-h-11" />
                    </div>
                    <div className={fieldClass}>
                        <Label htmlFor={`${uid}-essential`}>{t('plan.personalFinance.settings.essential')}</Label>
                        <Input id={`${uid}-essential`} inputMode="decimal" autoComplete="off"
                            value={essential} onChange={(e) => setEssential(e.target.value)} className="min-h-11" />
                    </div>
                    <div className={fieldClass}>
                        <Label htmlFor={`${uid}-cushion`}>{t('plan.personalFinance.settings.cushionMonths')}</Label>
                        <select id={`${uid}-cushion`} value={cushion} onChange={(e) => setCushion(e.target.value)}
                            className="min-h-11 rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100">
                            <option value="" disabled>{t('plan.personalFinance.settings.chooseCushion')}</option>
                            {Array.from({ length: 25 }, (_, months) => <option key={months} value={months}>{months}</option>)}
                        </select>
                    </div>
                    <div className={fieldClass}>
                        <Label htmlFor={`${uid}-date`}>{t('plan.personalFinance.settings.balanceDate')}</Label>
                        <Input id={`${uid}-date`} type="date" value={confirmToday && currentDate ? currentDate : balanceDate}
                            disabled={confirmToday && !!currentDate}
                            onChange={(e) => setBalanceDate(e.target.value)} className="min-h-11" />
                        <label className="flex min-h-11 items-center gap-2 text-sm text-gray-200">
                            <input type="checkbox" checked={confirmToday} disabled={!currentDate}
                                onChange={(e) => { setConfirmToday(e.target.checked); if (!e.target.checked) setPendingReviewed(false); }}
                                className="size-5 accent-teal-400" />
                            {t('plan.personalFinance.settings.confirmToday')}
                        </label>
                    </div>
                    <div className={fieldClass}>
                        <Label htmlFor={`${uid}-currency`}>{t('plan.personalFinance.settings.currency')}</Label>
                        <select id={`${uid}-currency`} value={currency}
                            onChange={(e) => setCurrency(e.target.value)}
                            className="min-h-11 rounded-lg border border-gray-700 bg-surface-1 px-3 text-base text-gray-100">
                            {[...new Set([currency, ...CURRENCIES])].map((code) => (
                                <option key={code} value={code}>{code}</option>
                            ))}
                        </select>
                    </div>
                    <label className="flex min-h-11 items-start gap-2 text-sm text-gray-200 sm:col-span-2 lg:col-span-3">
                        <input type="checkbox" checked={pendingReviewed} disabled={!currentDate || !confirmToday}
                            onChange={(e) => setPendingReviewed(e.target.checked)} className="mt-0.5 size-5 shrink-0 accent-teal-400" />
                        {t('plan.personalFinance.settings.confirmPending')}
                    </label>
                    <div className="flex flex-wrap items-center gap-3 sm:col-span-2 lg:col-span-3">
                        <Button type="submit" disabled={saving} className="min-h-11">
                            {saving ? t('plan.personalFinance.settings.saving') : t('plan.personalFinance.settings.save')}
                        </Button>
                        {saved && !error ? (
                            <span role="status" className="text-sm text-teal-300">
                                {t('plan.personalFinance.settings.saved')}
                            </span>
                        ) : null}
                        {error ? (
                            <p ref={firstErrorRef} tabIndex={-1} role="alert" className="text-sm text-rose-300">
                                {error}
                            </p>
                        ) : null}
                    </div>
                </form>
            </CardContent>
        </Card>
    );
}

function EntriesSection({
    entries,
    currency,
    locale,
    canMarkPending,
    range,
    onChanged,
}: {
    entries: PersonalFinanceEntry[];
    currency: string;
    locale: string;
    canMarkPending: boolean;
    range: ReturnType<typeof windowRange>;
    onChanged: () => void;
}) {
    const t = useT();
    const f = useFormat();
    const [editing, setEditing] = useState<PersonalFinanceEntry | 'new' | null>(null);
    const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
    const [deleteError, setDeleteError] = useState(false);
    const [busy, startBusy] = useTransition();

    const remove = (id: string) => {
        setDeleteError(false);
        startBusy(async () => {
            const result = await deletePersonalFinanceEntry(id);
            if (result.ok) {
                setConfirmDelete(null);
                onChanged();
            } else {
                setDeleteError(true);
            }
        });
    };

    return (
        <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 pb-3">
                <CardTitle as="h2" className="text-lg text-gray-100">
                    {t('plan.personalFinance.entries.title')}
                </CardTitle>
                {editing === null ? (
                    <Button type="button" variant="outline" onClick={() => setEditing('new')} className="min-h-11">
                        <Plus aria-hidden="true" className="size-4" />
                        {t('plan.personalFinance.entries.add')}
                    </Button>
                ) : null}
            </CardHeader>
            <CardContent className="grid gap-4">
                {canMarkPending && <p className="text-sm text-gray-300">{t('plan.personalFinance.entries.pendingHint')}</p>}
                {editing !== null ? (
                    <EntryForm
                        key={editing === 'new' ? 'new' : editing.id}
                        entry={editing === 'new' ? null : editing}
                        currency={currency}
                        locale={locale}
                        canMarkPending={canMarkPending}
                        onCancel={() => setEditing(null)}
                        onSaved={() => { setEditing(null); onChanged(); }}
                    />
                ) : null}
                {deleteError ? (
                    <p role="alert" className="text-sm text-rose-300">
                        {t('plan.personalFinance.entries.deleteError')}
                    </p>
                ) : null}
                {entries.length === 0 && editing === null ? (
                    <p className="text-sm text-gray-400">{t('plan.personalFinance.entries.empty')}</p>
                ) : (
                    <ul className="grid gap-2">
                        {entries.map((entry) => {
                            const label = `${entry.category || t(`plan.personalFinance.entries.${entry.kind}`)} · ${f.formatMarketDate(entry.date)}`;
                            return (
                                <li key={entry.id}
                                    className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-gray-800 px-3 py-2">
                                    <div className="min-w-0 basis-full sm:flex-1">
                                        <p className="break-words text-sm font-medium text-gray-100">
                                            {entry.category || t(`plan.personalFinance.entries.${entry.kind}`)}
                                            {entry.pending && <span className="ml-2 text-xs text-amber-300">{t('plan.personalFinance.entries.pending')}</span>}
                                            {entry.kind === 'expense' && entry.essential ? (
                                                <span className="ml-2 text-xs font-normal text-teal-300">
                                                    {t('plan.personalFinance.entries.essential')}
                                                </span>
                                            ) : null}
                                        </p>
                                        {entry.pending && (entry.date < range.from || entry.date > range.to) && (
                                            <p className="text-xs text-gray-300">{t('plan.personalFinance.entries.outsideHistoryRange')}</p>
                                        )}
                                        <p className="truncate text-xs text-gray-400">
                                            {f.formatMarketDate(entry.date)}
                                            {entry.note ? ` · ${entry.note}` : ''}
                                        </p>
                                    </div>
                                    <span className={`tabular-nums text-sm font-semibold ${entry.kind === 'income' ? 'text-teal-300' : 'text-gray-100'}`}>
                                        {entry.kind === 'income' ? '+' : '−'}{f.formatMoney(entry.amount, entry.currency ?? currency)}
                                    </span>
                                    {confirmDelete === entry.id ? (
                                        <span className="flex flex-wrap items-center gap-2">
                                            <span className="text-sm text-gray-200">
                                                {t('plan.personalFinance.entries.deleteConfirm')}
                                            </span>
                                            <Button type="button" size="sm" variant="destructive" disabled={busy}
                                                onClick={() => remove(entry.id)} className="min-h-11">
                                                {t('plan.personalFinance.entries.delete')}
                                            </Button>
                                            <Button type="button" size="sm" variant="outline" disabled={busy}
                                                onClick={() => setConfirmDelete(null)} className="min-h-11">
                                                {t('plan.personalFinance.entries.cancel')}
                                            </Button>
                                        </span>
                                    ) : (
                                        <span className="flex items-center gap-1">
                                            <Button type="button" size="icon" variant="ghost"
                                                aria-label={t('plan.personalFinance.entries.editAria', { label })}
                                                onClick={() => setEditing(entry)} className="min-h-11 min-w-11">
                                                <Pencil aria-hidden="true" className="size-4" />
                                            </Button>
                                            <Button type="button" size="icon" variant="ghost"
                                                aria-label={t('plan.personalFinance.entries.deleteAria', { label })}
                                                onClick={() => setConfirmDelete(entry.id)} className="min-h-11 min-w-11">
                                                <Trash2 aria-hidden="true" className="size-4" />
                                            </Button>
                                        </span>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                )}
            </CardContent>
        </Card>
    );
}

function EntryForm({
    entry,
    currency,
    locale,
    canMarkPending,
    onCancel,
    onSaved,
}: {
    entry: PersonalFinanceEntry | null;
    currency: string;
    locale: string;
    canMarkPending: boolean;
    onCancel: () => void;
    onSaved: () => void;
}) {
    const t = useT();
    const uid = useId();
    const [kind, setKind] = useState<'income' | 'expense'>(entry?.kind ?? 'expense');
    const [category, setCategory] = useState(entry?.category ?? '');
    const [essential, setEssential] = useState(entry?.essential ?? false);
    const [pendingExpense, setPendingExpense] = useState(entry?.pending ?? false);
    const [date, setDate] = useState(entry?.date || todayIso());
    const [amount, setAmount] = useState(entry ? amountText(entry.amount) : '');
    const [note, setNote] = useState(entry?.note ?? '');
    const [error, setError] = useState<string | null>(null);
    const [saving, startSaving] = useTransition();
    const errorRef = useRef<HTMLParagraphElement>(null);

    const submit = (event: React.FormEvent) => {
        event.preventDefault();
        const parsed = amount.trim() ? parseLocalizedNumber(amount, locale) : null;
        const input: EntryInput = {
            kind,
            category,
            essential,
            ...(canMarkPending ? { pending: kind === 'expense' && pendingExpense } : {}),
            date,
            amount: parsed ?? Number.NaN,
            // Editar conserva la divisa registrada; crear usa la del resumen.
            currency: entry?.currency ?? currency,
            note,
        };
        const field = validateEntry(input);
        if (field) {
            const key = ({
                kind: 'plan.personalFinance.entries.error',
                category: 'plan.personalFinance.entries.errorCategory',
                date: 'plan.personalFinance.entries.errorDate',
                amount: 'plan.personalFinance.entries.errorAmount',
            } as const)[field];
            setError(t(key));
            requestAnimationFrame(() => errorRef.current?.focus());
            return;
        }
        setError(null);
        startSaving(async () => {
            const result = entry
                ? await updatePersonalFinanceEntry(entry.id, input)
                : await createPersonalFinanceEntry(input);
            if (result.ok) onSaved();
            else setError(t('plan.personalFinance.entries.error'));
        });
    };

    return (
        <form onSubmit={submit} noValidate
            className="grid gap-4 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:grid-cols-2 lg:grid-cols-3">
            <fieldset className="grid gap-1.5">
                <legend className="text-sm font-medium text-gray-200">
                    {t('plan.personalFinance.entries.kind')}
                </legend>
                <div className="flex gap-2">
                    {(['expense', 'income'] as const).map((option) => (
                        <label key={option}
                            className="flex min-h-11 flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg border border-gray-700 px-3 text-sm text-gray-100 has-checked:border-teal-500 has-checked:bg-teal-950">
                            <input type="radio" name={`${uid}-kind`} value={option} checked={kind === option}
                                onChange={() => { setKind(option); if (option === 'income') setPendingExpense(false); }} className="size-4 accent-teal-400" />
                            {t(`plan.personalFinance.entries.${option}`)}
                        </label>
                    ))}
                </div>
            </fieldset>
            <div className="grid min-w-0 gap-1.5">
                <Label htmlFor={`${uid}-category`}>{t('plan.personalFinance.entries.category')}</Label>
                <Input id={`${uid}-category`} value={category} autoComplete="off"
                    onChange={(e) => setCategory(e.target.value)} className="min-h-11" />
            </div>
            <div className="grid min-w-0 gap-1.5">
                <Label htmlFor={`${uid}-amount`}>{t('plan.personalFinance.entries.amount')}</Label>
                <Input id={`${uid}-amount`} inputMode="decimal" autoComplete="off" value={amount}
                    onChange={(e) => setAmount(e.target.value)} className="min-h-11" />
            </div>
            <div className="grid min-w-0 gap-1.5">
                <Label htmlFor={`${uid}-date`}>{t('plan.personalFinance.entries.date')}</Label>
                <Input id={`${uid}-date`} type="date" value={date}
                    onChange={(e) => setDate(e.target.value)} className="min-h-11" />
            </div>
            <div className="grid min-w-0 gap-1.5">
                <Label htmlFor={`${uid}-note`}>{t('plan.personalFinance.entries.note')}</Label>
                <Input id={`${uid}-note`} value={note} autoComplete="off"
                    onChange={(e) => setNote(e.target.value)} className="min-h-11" />
            </div>
            {kind === 'expense' ? <>
                <label className="flex min-h-11 items-center gap-2 self-end text-sm text-gray-200">
                    <input type="checkbox" checked={essential}
                        onChange={(e) => setEssential(e.target.checked)} className="size-5 accent-teal-400" />
                    {t('plan.personalFinance.entries.essential')}
                </label>
                {canMarkPending && <label className="flex min-h-11 items-center gap-2 self-end text-sm text-gray-200">
                    <input type="checkbox" checked={pendingExpense} onChange={(e) => setPendingExpense(e.target.checked)}
                        className="size-5 accent-teal-400" />
                    {t('plan.personalFinance.entries.markPending')}
                </label>}
            </> : null}
            <div className="flex flex-wrap items-center gap-3 sm:col-span-2 lg:col-span-3">
                <Button type="submit" disabled={saving} className="min-h-11">
                    {saving ? t('plan.personalFinance.entries.saving') : t('plan.personalFinance.entries.save')}
                </Button>
                <Button type="button" variant="outline" disabled={saving} onClick={onCancel} className="min-h-11">
                    {t('plan.personalFinance.entries.cancel')}
                </Button>
                {error ? (
                    <p ref={errorRef} tabIndex={-1} role="alert" className="text-sm text-rose-300">{error}</p>
                ) : null}
            </div>
        </form>
    );
}

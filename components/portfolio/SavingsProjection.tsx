'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { getPlan, getSavingsProjection, type PlanRecord } from '@/lib/actions/plan.actions';
import PlanSetupButton from '@/components/plan/PlanSetupButton';
import { parseLocalizedNumber, parseLocalizedNumberDetailed } from '@/lib/i18n/parse-number';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { SavingsProjection as Projection } from '@/lib/plan/savings-projection';

// text-base en móvil: sin tamaño propio el campo heredaba el text-sm de la
// etiqueta (14 px) y iOS hacía zoom al enfocar; sm:text-sm como el resto
// de campos artesanales (ui/Input, ThesisHumanInputForm).
const control = 'min-h-[44px] w-full rounded-lg border border-gray-600 bg-gray-950 px-3 py-2 text-base text-gray-100 sm:text-sm';
// Divisas habituales; la del plan (SEK, DKK, NOK...) se añade si no está, como en PlanSetupDialog.
const CURRENCY_OPTIONS = ['EUR', 'USD', 'GBP', 'CHF', 'JPY'];
const panel = 'rounded-xl border border-gray-800 bg-gray-900/40 p-4';

export default function SavingsProjection() {
    const ti = useT();
    const locale = useLocale();
    const f = useFormat();
    const [plan, setPlan] = useState<PlanRecord | null>(null);
    const [projection, setProjection] = useState<Projection | null>(null);
    const [monthly, setMonthly] = useState(() => ti('portfolio.savings.monthlyInitial'));
    const [currency, setCurrency] = useState('EUR');
    const [years, setYears] = useState(20);
    const [dividendYield, setDividendYield] = useState('3');
    const [inflation, setInflation] = useState('2');
    const [rate, setRate] = useState(.05);
    const [loading, setLoading] = useState(true);
    const [simulating, setSimulating] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // Campo al que apunta el error de validación: se marca, se enlaza al aviso y recibe el foco.
    const [errorField, setErrorField] = useState<'currency' | 'monthly' | 'dividend' | 'inflation' | null>(null);
    const [assumptionsOpen, setAssumptionsOpen] = useState(false);
    // Cuenta cada fallo de validación: el foco se pide también si el mensaje y el campo no cambian.
    const [focusTick, setFocusTick] = useState(0);
    const [dirty, setDirty] = useState(false);
    const inputVersion = useRef(0);
    const [planVersion, setPlanVersion] = useState(0);

    useEffect(() => {
        if (!errorField) return;
        document.getElementById(`savings-${errorField}`)?.focus();
    }, [focusTick, errorField]);

    const fieldA11y = (field: NonNullable<typeof errorField>) => (error && errorField === field
        ? { 'aria-invalid': true as const, 'aria-describedby': 'savings-error' }
        : {});
    const failField = (message: string, field: NonNullable<typeof errorField>) => {
        if (field === 'dividend' || field === 'inflation') setAssumptionsOpen(true);
        setError(message);
        setErrorField(field);
        setFocusTick((tick) => tick + 1);
    };

    useEffect(() => {
        let active = true;
        // Presupuesto de la lectura inicial: sin él, una acción colgada
        // dejaba la sección en aria-busy y el botón deshabilitado en
        // «Calculando…» para siempre. Al agotarse se declara el error y
        // el formulario queda usable con los valores de ejemplo.
        const initial = Promise.race([
            Promise.all([getPlan(), getSavingsProjection()]),
            new Promise<never>((_, reject) => setTimeout(() => reject(new Error('timeout')), 20_000)),
        ]);
        initial.then(([record, data]) => {
            if (!active) return;
            setPlan(record);
            setProjection(data);
            if (typeof data.monthly_contribution === 'number') setMonthly(f.formatNumberForInput(data.monthly_contribution));
            // La proyección puede no devolver divisa aunque el plan ya la tenga
            // registrada (p. ej. plan legacy que acaba de fijarla): la divisa
            // del plan es la fuente y evita que el formulario vuelva a pedirla.
            const planCurrency = typeof record?.monthly_contribution_currency === 'string'
                ? record.monthly_contribution_currency.toUpperCase()
                : '';
            if (data.currency) setCurrency(data.currency);
            else if (planCurrency) setCurrency(planCurrency);
            else if (data.plan_exists) setCurrency('');
            if (data.horizon_years) setYears(data.horizon_years);
        }).catch(() => { if (active) setError(ti('portfolio.savings.errReadPlan')); })
            .finally(() => { if (active) setLoading(false); });
        return () => { active = false; };
    }, [planVersion, f, ti]); // f/ti cambian con el locale: importe y error se reformatean

    async function simulate(event: React.FormEvent) {
        event.preventDefault();
        setErrorField(null);
        if (!currency) {
            failField(ti('portfolio.savings.errCurrency'), 'currency');
            return;
        }
        const ambiguous = ([['monthly', monthly], ['dividend', dividendYield], ['inflation', inflation]] as const).find(([, value]) => {
            const parsed = parseLocalizedNumberDetailed(value, locale);
            return !parsed.ok && parsed.error === 'ambiguous';
        });
        if (ambiguous) {
            failField(ti('portfolio.transactionForm.errAmbiguous'), ambiguous[0]);
            return;
        }
        const amount = parseLocalizedNumber(monthly, locale);
        const yieldPct = parseLocalizedNumber(dividendYield, locale);
        const inflationPct = parseLocalizedNumber(inflation, locale);
        if (amount === null || amount < 0 || amount > 1_000_000 || yieldPct === null || yieldPct < 0 || yieldPct > 50 || inflationPct === null || inflationPct <= -99 || inflationPct > 100) {
            const badField = amount === null || amount < 0 || amount > 1_000_000
                ? 'monthly'
                : yieldPct === null || yieldPct < 0 || yieldPct > 50 ? 'dividend' : 'inflation';
            failField(ti('portfolio.savings.errRange'), badField);
            return;
        }
        const submittedVersion = inputVersion.current;
        setSimulating(true);
        setError(null);
        try {
            setProjection(await getSavingsProjection({ monthly: amount, years, currency, dividendYield: yieldPct / 100, inflation: inflationPct / 100 }));
            // Inputs remain editable while the request is in flight. A late
            // result belongs to the submitted fields, not subsequent edits.
            setDirty(inputVersion.current !== submittedVersion);
        } catch {
            setError(ti('portfolio.savings.errCalc'));
        } finally { setSimulating(false); }
    }
    const selected = projection?.scenarios.find((item) => Math.abs(item.annual_total_return - rate) < 1e-8);
    const unit = projection?.currency;
    const money = (n: number) => f.formatMoney(n, unit ?? 'EUR');
    const edit = () => { inputVersion.current += 1; setDirty(true); };
    return (
        <section className="mb-6 grid min-w-0 gap-4" aria-labelledby="savings-title" aria-busy={loading}>
            <div><h2 id="savings-title" className="text-xl font-semibold text-gray-100">{ti('portfolio.savings.title')}</h2></div>
            <form onSubmit={simulate} className={`${panel} grid gap-4`}>
                <p className="text-sm text-teal-300">{plan ? ti('portfolio.savings.connectedPlan') : ti('portfolio.savings.exampleUnsaved')}</p>
                <div className="grid gap-3 sm:grid-cols-2">
                    <label className="grid gap-1 text-sm">{ti('portfolio.savings.monthlyLabel')}<input id="savings-monthly" {...fieldA11y('monthly')} className={control} inputMode="decimal" value={monthly} onChange={(e) => { setMonthly(e.target.value); edit(); }} /></label>
                    <label className="grid gap-1 text-sm">{ti('portfolio.savings.currencyLabel')}<select id="savings-currency" {...fieldA11y('currency')} className={control} value={currency} onChange={(e) => { setCurrency(e.target.value); edit(); }}><option value="">{ti('portfolio.savings.currencyPlaceholder')}</option>{(currency && !CURRENCY_OPTIONS.includes(currency) ? [currency, ...CURRENCY_OPTIONS] : CURRENCY_OPTIONS).map((c) => <option key={c}>{c}</option>)}</select></label>
                </div>
                <fieldset><legend className="mb-2 text-sm">{ti('portfolio.savings.horizonLegend')}</legend><div className="grid grid-cols-4 gap-2">{Array.from(new Set([5, 10, 20, 30, years])).sort((a, b) => a - b).map((y) => <button key={y} type="button" disabled={simulating} aria-pressed={years === y} className={`min-h-[44px] rounded-lg border px-2 text-sm ${years === y ? 'border-teal-500 bg-teal-950 text-teal-200' : 'border-gray-700'}`} onClick={() => { setYears(y); edit(); }}>{ti('portfolio.savings.yearsLabel', { n: y })}</button>)}</div></fieldset>
                <details open={assumptionsOpen} onToggle={(e) => setAssumptionsOpen(e.currentTarget.open)}><summary className="min-h-[44px] cursor-pointer py-2 text-sm text-teal-300">{ti('portfolio.savings.assumptionsSummary')}</summary><div className="grid gap-3 sm:grid-cols-2">
                    <label className="grid gap-1 text-sm">{ti('portfolio.savings.dividendLabel')}<input id="savings-dividend" {...fieldA11y('dividend')} className={control} inputMode="decimal" value={dividendYield} onChange={(e) => { setDividendYield(e.target.value); edit(); }} /></label>
                    <label className="grid gap-1 text-sm">{ti('portfolio.savings.inflationLabel')}<input id="savings-inflation" {...fieldA11y('inflation')} className={control} inputMode="decimal" value={inflation} onChange={(e) => { setInflation(e.target.value); edit(); }} /></label>
                </div></details>
                <p className="rounded-lg bg-gray-800/60 p-3 text-sm text-gray-300">{ti('portfolio.savings.assumptionsNote')}</p>
                <button disabled={simulating} aria-busy={simulating} className="min-h-[44px] rounded-lg bg-teal-700 px-4 py-2 font-semibold text-white disabled:opacity-50">{simulating ? ti('portfolio.savings.calculating') : ti('portfolio.savings.simulateCta')}</button>
            </form>
            {error ? <p id="savings-error" role="alert" className="rounded-lg border border-amber-700 p-3 text-sm text-amber-200">{error}</p> : null}
            {dirty ? <p role="status" className="text-sm text-amber-200">{ti('portfolio.savings.dirtyNotice')}</p> : null}
            {projection?.status === 'currency_missing' ? <p role="status" className="text-sm text-amber-200">{ti('portfolio.savings.currencyMissing')}</p> : null}
            {selected && unit ? <div className={`${panel} grid gap-3`}>
                <h3 className="text-lg font-semibold">{ti('portfolio.savings.inYears', { years: selected.years })}</h3>
                <p className="text-3xl font-semibold text-teal-300">{money(selected.terminal_value)}</p>
                <p className="text-sm text-gray-400">{ti('portfolio.savings.hypothesisLine', { rate: f.formatNumber(rate * 100) })}</p>
                <dl className="grid gap-3 text-sm">{[[ti('portfolio.savings.rowContributed'), selected.contributed], [ti('portfolio.savings.rowSimulated'), selected.simulated_return], [ti('portfolio.savings.rowToday'), selected.terminal_value_today_money]].map(([label, value]) => <div key={String(label)} className="flex flex-wrap justify-between gap-x-4 gap-y-1"><dt>{label}</dt><dd className="font-semibold">{money(Number(value))}</dd></div>)}</dl>
                <h4 className="border-t border-gray-700 pt-3 font-semibold">{ti('portfolio.savings.dividendsTitle')}</h4>
                <p>{ti('portfolio.savings.grossPerYear', { amount: money(selected.terminal_annual_gross_dividend) })}<br /><span className="text-sm text-gray-400">{ti('portfolio.savings.monthlyEquiv', { amount: money(selected.terminal_monthly_gross_dividend_equivalent) })}</span></p>
                <p className="text-sm text-gray-400">{ti('portfolio.savings.dividendHypothesis', { yield: f.formatNumber(selected.terminal_dividend_yield * 100) })}</p>
                <fieldset><legend className="mb-2 text-sm">{ti('portfolio.savings.compareLegend')}</legend><div className="grid gap-2">{projection.scenarios.map((item) => <button type="button" key={item.annual_total_return} onClick={() => setRate(item.annual_total_return)} aria-pressed={Math.abs(rate - item.annual_total_return) < 1e-8} className={`flex min-h-[44px] flex-wrap justify-between gap-2 rounded-lg border px-3 py-2 text-sm ${rate === item.annual_total_return ? 'border-teal-500 text-teal-200' : 'border-gray-700'}`}><span>{ti('portfolio.savings.scenarioLabel', { rate: f.formatNumber(item.annual_total_return * 100) })}</span><b>{money(item.terminal_value)}</b></button>)}</div></fieldset>
                {projection.montecarlo ? <p className="border-t border-gray-700 pt-3 text-sm text-gray-300">{ti('portfolio.savings.montecarloLine', { p10: money(projection.montecarlo.terminal_today_money.p10), p50: money(projection.montecarlo.terminal_today_money.p50), p90: money(projection.montecarlo.terminal_today_money.p90), sigma: f.formatNumber(projection.montecarlo.assumptions.sigma_annual * 100) })}</p> : null}
                <p className="text-sm text-gray-400">{ti('portfolio.savings.disclaimer')}</p>
            </div> : null}
            <div className={`${panel} grid gap-3 text-sm`}>
                <h3 className="font-semibold">{ti('portfolio.savings.planPanelTitle')}</h3>
                <PlanSetupButton triggerLabel={plan ? ti('portfolio.savings.editPlan') : ti('portfolio.savings.setupPlan')} initial={plan} onSaved={() => { setLoading(true); setDirty(false); setPlanVersion((v) => v + 1); }} />
                <Link prefetch={false} className="inline-flex min-h-[44px] items-center text-teal-300" href="/plan">{ti('portfolio.savings.dcaSplitLink')}</Link>
            </div>
        </section>
    );
}

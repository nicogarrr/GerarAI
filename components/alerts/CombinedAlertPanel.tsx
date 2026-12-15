'use client';

/**
 * Alta de alertas por cruce de medias y combinadas.
 *
 * Se monta siempre en Alertas (sin puerta env en la UI desde 2026-12-15;
 * el motor nace encendido y, si se apaga en el servidor, el backend
 * rechaza el alta). La explicación del mecanismo va
 * tras la viñeta (i) del título, como el resto de paneles.
 */

import { useState } from 'react';
import { ALERT_RULES_REFRESH } from '@/lib/alerts/inbox';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { InfoTip } from '@/components/ui/info-tip';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { useT } from '@/lib/i18n/client';
import {
    createCompoundAlertResult,
    type CompoundCondition,
} from '@/lib/actions/alerts.actions';

type LeafKind = 'price_above' | 'price_below' | 'price_change' | 'ma_cross';

interface LeafState {
    kind: LeafKind;
    value: string;
    operator: '>' | '<';
    fast: string;
    slow: string;
    direction: 'up' | 'down';
}

const emptyLeaf = (kind: LeafKind): LeafState => ({
    kind,
    value: '',
    operator: '<',
    fast: '20',
    slow: '50',
    direction: 'up',
});

function leafToCondition(leaf: LeafState): CompoundCondition | null {
    if (leaf.kind === 'ma_cross') {
        const fast = Number(leaf.fast);
        const slow = Number(leaf.slow);
        if (!Number.isInteger(fast) || !Number.isInteger(slow) || fast < 2 || slow <= fast) {
            return null;
        }
        return { kind: 'ma_cross', fast, slow, direction: leaf.direction };
    }
    const value = Number(leaf.value.replace(',', '.'));
    if (!Number.isFinite(value) || (leaf.kind !== 'price_change' && value <= 0)) {
        return null;
    }
    if (leaf.kind === 'price_change') {
        return { kind: 'price_change', operator: leaf.operator, value };
    }
    return { kind: leaf.kind, value };
}

const fieldClass = 'bg-surface-2 border-gray-600 text-gray-100 h-11 text-base sm:h-9 sm:text-sm w-full';

function LeafFields({
    idPrefix,
    leaf,
    onChange,
    hideKind = false,
}: {
    idPrefix: string;
    leaf: LeafState;
    onChange: (next: LeafState) => void;
    hideKind?: boolean;
}) {
    const ti = useT();
    return (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {!hideKind && (
            <div>
                <Label htmlFor={`${idPrefix}-kind`} className="text-gray-300">
                    {ti('alerts.form.type')}
                </Label>
                <Select
                    value={leaf.kind}
                    onValueChange={(kind: LeafKind) => onChange({ ...leaf, kind })}
                >
                    <SelectTrigger id={`${idPrefix}-kind`} className={fieldClass}>
                        <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                        <SelectItem value="price_below">{ti('alerts.compound.kindPriceBelow')}</SelectItem>
                        <SelectItem value="price_above">{ti('alerts.compound.kindPriceAbove')}</SelectItem>
                        <SelectItem value="price_change">{ti('alerts.compound.kindPriceChange')}</SelectItem>
                        <SelectItem value="ma_cross">{ti('alerts.compound.kindMaCross')}</SelectItem>
                    </SelectContent>
                </Select>
            </div>
            )}
            {leaf.kind === 'ma_cross' ? (
                <>
                    <div>
                        <Label htmlFor={`${idPrefix}-direction`} className="text-gray-300">
                            {ti('alerts.compound.direction')}
                        </Label>
                        <Select
                            value={leaf.direction}
                            onValueChange={(direction: 'up' | 'down') =>
                                onChange({ ...leaf, direction })}
                        >
                            <SelectTrigger
                                id={`${idPrefix}-direction`}
                                className={`${fieldClass} min-h-11 text-left whitespace-normal data-[size=default]:h-auto *:data-[slot=select-value]:line-clamp-none`}
                            >
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent className="max-w-[var(--radix-select-trigger-width)]">
                                <SelectItem value="up">{ti('alerts.compound.directionUp')}</SelectItem>
                                <SelectItem value="down">{ti('alerts.compound.directionDown')}</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>
                    <div>
                        <Label htmlFor={`${idPrefix}-fast`} className="text-gray-300">
                            {ti('alerts.compound.fast')}
                        </Label>
                        <Input
                            id={`${idPrefix}-fast`}
                            inputMode="numeric"
                            value={leaf.fast}
                            onChange={(event) => onChange({ ...leaf, fast: event.target.value })}
                            className={fieldClass}
                        />
                    </div>
                    <div>
                        <Label htmlFor={`${idPrefix}-slow`} className="text-gray-300">
                            {ti('alerts.compound.slow')}
                        </Label>
                        <Input
                            id={`${idPrefix}-slow`}
                            inputMode="numeric"
                            value={leaf.slow}
                            onChange={(event) => onChange({ ...leaf, slow: event.target.value })}
                            className={fieldClass}
                        />
                    </div>
                </>
            ) : (
                <>
                    {leaf.kind === 'price_change' && (
                        <div>
                            <Label htmlFor={`${idPrefix}-operator`} className="text-gray-300">
                                {ti('alerts.compound.operator')}
                            </Label>
                            <Select
                                value={leaf.operator}
                                onValueChange={(operator: '>' | '<') =>
                                    onChange({ ...leaf, operator })}
                            >
                                <SelectTrigger id={`${idPrefix}-operator`} className={fieldClass}>
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="<">{ti('alerts.form.operatorLt')}</SelectItem>
                                    <SelectItem value=">">{ti('alerts.form.operatorGt')}</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                    )}
                    <div>
                        <Label htmlFor={`${idPrefix}-value`} className="text-gray-300">
                            {ti('alerts.compound.value')}
                        </Label>
                        <Input
                            id={`${idPrefix}-value`}
                            inputMode="decimal"
                            value={leaf.value}
                            onChange={(event) => onChange({ ...leaf, value: event.target.value })}
                            className={fieldClass}
                        />
                    </div>
                </>
            )}
        </div>
    );
}

export default function CombinedAlertPanel() {
    const ti = useT();
    const [mode, setMode] = useState<'cross' | 'combined'>('cross');
    const [symbol, setSymbol] = useState('');
    const [logic, setLogic] = useState<'all' | 'any'>('all');
    const [first, setFirst] = useState<LeafState>(emptyLeaf('ma_cross'));
    const [second, setSecond] = useState<LeafState>(emptyLeaf('price_below'));
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    /** Error del símbolo, pegado a su campo (aria-invalid/describedby). */
    const [symbolError, setSymbolError] = useState<string | null>(null);

    async function submit() {
        setMessage(null);
        setError(null);
        // Símbolo vacío o inválido: error junto al campo y foco en él, no un
        // «revisa los valores» genérico al final del panel.
        const cleanSymbol = symbol.trim().toUpperCase();
        if (!cleanSymbol || !/^[A-Z0-9.\-]{1,20}$/.test(cleanSymbol)) {
            setSymbolError(ti(cleanSymbol
                ? 'alerts.compound.symbolInvalid'
                : 'alerts.compound.symbolRequired'));
            document.getElementById('compound-symbol')?.focus();
            return;
        }
        setSymbolError(null);
        const firstCondition = leafToCondition(
            mode === 'cross' ? { ...first, kind: 'ma_cross' } : first,
        );
        const secondCondition = mode === 'combined' ? leafToCondition(second) : null;
        if (!firstCondition
            || (mode === 'combined' && !secondCondition)) {
            setError(ti('alerts.compound.invalid'));
            return;
        }
        const spec: CompoundCondition = mode === 'cross'
            ? firstCondition
            : {
                kind: 'combined',
                logic,
                conditions: [firstCondition, secondCondition as CompoundCondition],
            };
        setBusy(true);
        try {
            const result = await createCompoundAlertResult({ symbol: cleanSymbol, spec });
            if (result.ok) {
                setMessage(ti('alerts.compound.created'));
                // router.refresh conserva el estado local de la lista de reglas.
                window.dispatchEvent(new Event(ALERT_RULES_REFRESH));
            } else {
                setError(result.message);
            }
        } catch {
            setError(ti('alerts.compound.invalid'));
        } finally {
            setBusy(false);
        }
    }

    return (
        <Card className="border-gray-700/60 bg-surface-1 p-4 sm:p-5">
            <div className="flex items-center gap-1">
                <h2 className="text-base font-semibold text-gray-100">
                    {ti('alerts.compound.title')}
                </h2>
                <InfoTip label={ti('alerts.compound.title')}>
                    {ti('alerts.compound.info')}
                </InfoTip>
            </div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div>
                    <Label htmlFor="compound-symbol" className="text-gray-300">
                        {ti('alerts.compound.symbol')}
                    </Label>
                    <TickerSearchInput
                        id="compound-symbol"
                        value={symbol}
                        onValueChange={(next) => { setSymbol(next.toUpperCase()); setSymbolError(null); }}
                        onSelect={(stock) => { setSymbol(stock.symbol.toUpperCase()); setSymbolError(null); }}
                        placeholder="AAPL"
                        ariaLabel={ti('alerts.compound.symbol')}
                        className={fieldClass}
                        invalid={symbolError !== null}
                        describedBy="compound-symbol-error"
                    />
                    {symbolError ? (
                        <p id="compound-symbol-error" role="alert" className="mt-1 text-sm text-red-300">
                            {symbolError}
                        </p>
                    ) : null}
                </div>
                <div>
                    <Label htmlFor="compound-mode" className="text-gray-300">
                        {ti('alerts.form.type')}
                    </Label>
                    <Select
                        value={mode}
                        onValueChange={(next: 'cross' | 'combined') => setMode(next)}
                    >
                        <SelectTrigger id="compound-mode" className={fieldClass}>
                            <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                            <SelectItem value="cross">{ti('alerts.compound.modeCross')}</SelectItem>
                            <SelectItem value="combined">{ti('alerts.compound.modeCombined')}</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
            </div>

            {mode === 'cross' ? (
                <div className="mt-3">
                    <LeafFields
                        idPrefix="compound-cross"
                        leaf={{ ...first, kind: 'ma_cross' }}
                        onChange={setFirst}
                        hideKind
                    />
                </div>
            ) : (
                <div className="mt-3 grid gap-4">
                    <div className="sm:max-w-xs">
                        <Label htmlFor="compound-logic" className="text-gray-300">
                            {ti('alerts.compound.logic')}
                        </Label>
                        <Select
                            value={logic}
                            onValueChange={(next: 'all' | 'any') => setLogic(next)}
                        >
                            <SelectTrigger id="compound-logic" className={fieldClass}>
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="all">{ti('alerts.compound.logicAll')}</SelectItem>
                                <SelectItem value="any">{ti('alerts.compound.logicAny')}</SelectItem>
                            </SelectContent>
                        </Select>
                    </div>
                    <fieldset className="grid gap-2">
                        <legend className="text-sm font-medium text-gray-200">
                            {ti('alerts.compound.condition', { n: 1 })}
                        </legend>
                        <LeafFields idPrefix="compound-first" leaf={first} onChange={setFirst} />
                    </fieldset>
                    <fieldset className="grid gap-2">
                        <legend className="text-sm font-medium text-gray-200">
                            {ti('alerts.compound.condition', { n: 2 })}
                        </legend>
                        <LeafFields idPrefix="compound-second" leaf={second} onChange={setSecond} />
                    </fieldset>
                </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-3">
                <Button type="button" onClick={submit} disabled={busy} className="min-h-11">
                    {busy ? ti('alerts.compound.creating') : ti('alerts.compound.create')}
                </Button>
                {message && <p role="status" className="text-sm text-teal-300">{message}</p>}
                {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
            </div>
        </Card>
    );
}

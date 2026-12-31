'use client';

import { useState } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { RecordList, researchHrefFor, type DataRecord, type ReplaceRecord } from '@/components/data/RecordViews';
import { applyCorporateAction, getCorporateActions } from '@/lib/actions/corporate-actions.actions';
import { showErrorToast } from '@/lib/toast';
import { useT, useFormat } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { Formatters } from '@/lib/format';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { countPendingCorporateActions, dedupeCorporateActions, isFutureSplit, isHistoricalCorporateAction, sortCorporateActions } from '@/lib/research/corporate-actions-list';

interface CorporateActionsViewProps {
    initialActions: DataRecord[];
    emptyMessage?: string;
    ticker?: string | null;
}

/** Etiquetas visibles de esas columnas. Sin este mapa el usuario leía
 *  `ticker · action_type · description · effective_date · ratio` en crudo. */
function corporateActionLabels(ti: TFunction): Record<string, string> {
    return {
        ticker: ti('common.labels.ticker'),
        action_type: ti('corporateActions.labels.actionType'),
        description: ti('corporateActions.labels.description'),
        effective_date: ti('corporateActions.labels.effectiveDate'),
        ratio: ti('corporateActions.labels.ratio'),
        applied: ti('corporateActions.labels.applied'),
        applied_at: ti('corporateActions.labels.appliedAt'),
    };
}

/** action_type del backend (CorporateActionInput: split|reverse_split|
 *  ticker_change|merger|spin_off). Desconocido -> tal cual, nunca inventado. */
function corporateActionTypeLabels(ti: TFunction): Record<string, string> {
    return {
        split: ti('corporateActions.types.split'),
        reverse_split: ti('corporateActions.types.reverseSplit'),
        ticker_change: ti('corporateActions.types.tickerChange'),
        merger: ti('corporateActions.types.merger'),
        spin_off: ti('corporateActions.types.spinOff'),
        dividend: ti('corporateActions.types.dividend'),
    };
}

/** Descripción de un dividendo declarado: importe por acción con su divisa,
 *  fecha de pago si consta y matiz de ajuste por splits si aplica. */
function dividendDescription(ti: TFunction, f: Formatters, record: DataRecord, fallback: unknown): string {
    if (record.action_type === 'dividend' && typeof record.amount_per_share === 'number' && typeof record.currency === 'string') {
        return ti('corporateActions.dividend.base', { amount: f.formatMoney(record.amount_per_share, record.currency) })
            + (record.pay_date ? ti('corporateActions.dividend.payDate', { date: f.formatMarketDate(record.pay_date as string) }) : '')
            + (record.source === 'yahoo_finance' ? ti('corporateActions.dividend.adjusted') : '');
    }
    // Dos importes de Yahoo en la misma fecha ex (corporate_actions.py): el backend lo dice en castellano.
    const uncertain = f.locale === 'en' && typeof fallback === 'string' ? /^Importe incierto: (.+) (\S+) en la misma fecha ex$/.exec(fallback) : null;
    if (uncertain) return ti('corporateActions.dividend.uncertain', { amounts: uncertain[1], currency: uncertain[2] });
    return String(fallback ?? ti('common.na'));
}

function recordActionId(record: DataRecord): number {
    const value = record.id ?? record.action_id;
    const parsed = typeof value === 'number' ? value : Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
}

/** El backend no manda `status`: el estado vive en `applied` / `applied_at`. */
function isApplied(record: DataRecord): boolean {
    if (record.applied === true) return true;
    if (record.applied === false) return false;
    return typeof record.applied_at === 'string' && record.applied_at !== '';
}

/** Posición actual (cantidad > 0) según el backend. Sin `in_portfolio`
 *  (payload anterior) se cae a `no_position`, el alcance previo. */
function isInPortfolio(record: DataRecord): boolean {
    if (typeof record.in_portfolio === 'boolean') return record.in_portfolio;
    return record.no_position !== true;
}

/** Lo próximo primero y lo pasado después (sortCorporateActions). */
const today = () => new Date().toISOString().slice(0, 10);

export default function CorporateActionsView({ initialActions, emptyMessage, ticker }: CorporateActionsViewProps) {
    const ti = useT();
    const f = useFormat();
    const [applyingId, setApplyingId] = useState<number | null>(null);
    // Por defecto solo mi cartera: los eventos de empresas sin posición
    // (no_position) eran ruido (201 ajenos en la auditoría 6041149c). Con
    // ?ticker= explícito se respeta esa empresa aunque no haya posición.
    const [onlyMine, setOnlyMine] = useState(true);
    // Histórico ya reflejado (split anterior a tu primera operación):
    // oculto por defecto. Mezclado con lo accionable llenaba la primera
    // página con el historial de un solo ticker; se revela con su
    // interruptor y su cuenta entra en el desglose.
    const [showHistorical, setShowHistorical] = useState(false);
    // La lista vive aquí, no solo en RecordList: su estado interno nace de
    // `records` y no sigue a las props, así que sin remontar por alcance el
    // checkbox cambiaba el texto «ocultos» pero la tabla no revelaba nada.
    // Un evento, una fila: duplicados ya en BD no se pintan dos veces ni
    // cuentan dos veces en visibles/ocultos/total.
    const [actions, setActions] = useState<DataRecord[]>(() => dedupeCorporateActions(initialActions, ticker));

    // Filtro por empresa al llegar desde la ficha (?ticker=): se aplica a la
    // lista inicial Y a cada refetch, o la tabla volveria a mostrar todas las
    // empresas tras aplicar una accion.
    const matchesTicker = (record: DataRecord): boolean =>
        !ticker || String(record.ticker ?? '').toUpperCase() === ticker;
    const matchesScope = (record: DataRecord): boolean =>
        matchesTicker(record)
        && (!onlyMine || Boolean(ticker) || isInPortfolio(record))
        && (showHistorical || !isHistoricalCorporateAction(record));
    // Orden por fecha también en cliente: los dividendos declarados
    // llegaban al final de la lista sin importar su fecha ex.
    const asOf = today();
    const visibleActions = sortCorporateActions(actions.filter(matchesScope), asOf);
    // Universo del desglose: con ?ticker= solo esa empresa. Antes el
    // total era toda la lista y «ocultos por filtro» contaba empresas
    // ajenas que ni se habían pedido (anunciaba más de lo que enseñaba).
    const universe = actions.filter(matchesTicker);
    const pendingCount = countPendingCorporateActions(universe, asOf);
    // Conteos que cuadran sobre el universo deduplicado:
    // visibles + ocultos fuera de cartera + históricos ocultos = total.
    // Un histórico de una empresa ajena cuenta como ajeno (es el primer
    // filtro que lo esconde), no dos veces.
    const inScope = actions.filter((record) =>
        matchesTicker(record) && (!onlyMine || Boolean(ticker) || isInPortfolio(record)));
    const hiddenHistorical = showHistorical
        ? 0
        : inScope.filter(isHistoricalCorporateAction).length;
    const hiddenForeign = universe.length - visibleActions.length - hiddenHistorical;

    const handleApply = async (record: DataRecord, replace: ReplaceRecord) => {
        const actionId = recordActionId(record);
        if (!Number.isFinite(actionId)) {
            toast.error(ti('corporateActions.toast.invalidId'));
            return;
        }
        setApplyingId(actionId);
        try {
            // El registro aplicado lo devuelve el backend (applied/applied_at):
            // la fila se pinta con ESA respuesta. Antes solo se mostraba un
            // toast y la fila seguía con el botón «Aplicar» habilitado hasta
            // un refresco manual.
            const appliedRecord = await applyCorporateAction(actionId);
            replace(appliedRecord);
            toast.success(ti('corporateActions.toast.applied'));
        } catch (error) {
            showErrorToast(error, { onRetry: () => handleApply(record, replace) });
        } finally {
            setApplyingId(null);
        }
    };

    return (
        <div className="[&_a.font-mono]:inline-flex [&_a.font-mono]:min-h-11 [&_a.font-mono]:min-w-11 [&_a.font-mono]:items-center">
        <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-gray-300">
            {!ticker ? (
                <label className="inline-flex min-h-11 cursor-pointer items-center gap-2">
                    <input
                        checked={onlyMine}
                        className="size-4 accent-teal-400"
                        onChange={(event) => setOnlyMine(event.target.checked)}
                        type="checkbox"
                    />
                    {ti('corporateActions.filter.onlyMine')}
                </label>
            ) : null}
            <label className="inline-flex min-h-11 cursor-pointer items-center gap-2">
                <input
                    checked={showHistorical}
                    className="size-4 accent-teal-400"
                    onChange={(event) => setShowHistorical(event.target.checked)}
                    type="checkbox"
                />
                {ti('corporateActions.filter.showHistorical')}
            </label>
            <span className="font-medium text-gray-200">
                {pendingCount > 0
                    ? ti(pendingCount === 1 ? 'corporateActions.summary.pendingOne' : 'corporateActions.summary.pending', { n: pendingCount })
                    : ti('corporateActions.summary.none')}
            </span>
            <span className="text-gray-500">{ti('corporateActions.filter.breakdown', { visible: visibleActions.length, foreign: hiddenForeign, historical: hiddenHistorical, total: universe.length })}</span>
        </div>
        <RecordList
            // Remontar al cambiar el alcance: RecordList siembra su estado
            // desde `records` una sola vez (ver nota en `actions`).
            key={`${ticker ?? 'todas'}-${onlyMine ? 'cartera' : 'todas'}-${showHistorical ? 'historico' : 'accionables'}`}
            title={ti('corporateActions.view.title')}
            titleAs="h2"
            // La página ya muestra título, descripción y recuento: no se repiten en la tarjeta.
            hideTitle
            records={visibleActions}
            fetchRecords={async () => {
                const fresh = dedupeCorporateActions(await getCorporateActions() as DataRecord[], ticker);
                setActions(fresh);
                return sortCorporateActions(fresh.filter(matchesScope), today());
            }}
            // Columnas que sí sirve GET /api/corporate-actions
            // (corporate_actions._payload). `status` no está en ese payload:
            // la columna se pintaba siempre a «—».
            columns={['ticker', 'action_type', 'description', 'effective_date', 'ratio', 'applied']}
            columnLabels={corporateActionLabels(ti)}
            // Sin «fuente yahoo_finance» por dato (regla de Nico, 2026-10-28):
            // solo queda el matiz sustantivo de ajuste por splits.
            formatColumns={{
                action_type: (value) =>
                    typeof value === 'string'
                        ? corporateActionTypeLabels(ti)[value] ?? value
                        : String(value ?? '—'),
                effective_date: (value) => f.formatMarketDate(value as string | null),
                description: (value, record) => dividendDescription(ti, f, record, value),
                ratio: (value) => f.formatNumber(value as number | string | null, { maximumFractionDigits: 4 }),
            }}
            emptyMessage={visibleActions.length === 0 && hiddenHistorical > 0 && hiddenForeign === 0
                ? ti('corporateActions.filter.emptyHistorical', { n: hiddenHistorical })
                : !ticker && hiddenForeign > 0 && visibleActions.length === 0 ? ti('corporateActions.filter.emptyMine', { n: hiddenForeign }) : emptyMessage ?? (ticker ? ti('corporateActions.emptyForTicker', { ticker }) : ti('corporateActions.empty'))}
            pageSize={25}
            paginationLabel={ti('corporateActions.paginationLabel')}
            linkColumns={{ ticker: (record) => researchHrefFor(record) }}
            rowActions={(record, _index, replace) => {
                const actionId = recordActionId(record);
                // Dividendo declarado del proveedor: solo informativo, el cobro
                // se registra a mano en la cartera.
                if (record.action_type === 'dividend') {
                    return record.declared === false
                        ? <span className="text-xs text-gray-500/90">{ti('corporateActions.row.uncertainAmount')}</span>
                        : <span className="text-xs text-gray-500">{ti('corporateActions.row.fromProvider')}</span>;
                }
                if (isApplied(record)) {
                    return (
                        <span className="inline-flex items-center gap-1.5 text-xs text-gray-500">
                            <CheckCircle2 className="h-4 w-4 text-teal-400" />
                            {ti('corporateActions.row.applied')}
                        </span>
                    );
                }
                // Split anterior a tu primera operación: tus acciones ya se
                // compraron después, así que está reflejado y no se aplica.
                if (record.historical === true) {
                    return (
                        <span className="text-xs text-gray-500">{ti('corporateActions.row.historical')}</span>
                    );
                }
                // Empresa fuera de tu cartera: no hay posición ni operaciones que ajustar.
                if (record.no_position === true) {
                    return (
                        <span className="text-xs text-gray-500">{ti('corporateActions.row.noPosition')}</span>
                    );
                }
                if (isFutureSplit(record, asOf)) {
                    return <span className="text-xs text-gray-400">{ti('corporateActions.row.upcoming')}</span>;
                }
                return (
                    <Button
                        size="sm"
                        variant="outline"
                        disabled={!Number.isFinite(actionId) || applyingId === actionId}
                        onClick={() => handleApply(record, (patch) => {
                            replace(patch);
                            setActions((current) => current.map((row) => (
                                recordActionId(row) === actionId ? { ...row, ...patch } : row
                            )));
                        })}
                        className="min-h-11 gap-1.5 border-teal-800 px-3 text-teal-300 hover:bg-teal-900/20 hover:text-teal-200"
                    >
                        {applyingId === actionId ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                            <CheckCircle2 className="h-3.5 w-3.5" />
                        )}
                        {ti('common.actions.apply')}
                    </Button>
                );
            }}
        />
        </div>
    );
}

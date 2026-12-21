'use client';

import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { BellOff, BellRing, ChevronDown, MoreHorizontal, Pencil, Trash2 } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Pagination } from '@/components/ui/pagination';
import { useFormat, useT } from '@/lib/i18n/client';
import type { Alert, AlertType } from '@/lib/actions/alerts.actions';
import { DEFAULT_PAGE_SIZE, paginateItems } from '@/lib/ux/pagination';
import {
    alertOriginCounts,
    canEditAlert,
    dedupedRules,
    entryRules,
    filterAlerts,
    groupAlertEntries,
    groupRuleCount,
    groupTypeCounts,
    hasFiredEver,
    isCurrentlyTriggeredAlert,
    presentAlertTypes,
    sortFiredFirst,
    type AlertListEntry,
    type AlertListFilter,
    type AlertListKind,
} from '@/lib/alerts/list-view';
import { parseAlertListUrlState, serializeAlertListUrlState } from '@/lib/alerts/list-url-state';

export type AlertListActions = {
    onEdit: (alert: Alert) => void;
    onSnooze: (alert: Alert) => void;
    onReactivate: (alert: Alert) => void;
    onDelete: (alert: Alert) => void;
    /** Acciones en lote sobre las reglas seleccionadas (A13-F2a). */
    onBulkSnooze?: (alerts: Alert[]) => void;
    onBulkDelete?: (alerts: Alert[]) => void;
};

export type AlertListBusy = {
    snoozing: string | null;
    deleting: string | null;
    /** Una acción en lote está en curso: los botones del lote se bloquean. */
    bulk?: boolean;
    /** Progreso del lote en curso, para anunciarlo en la barra de lote. */
    bulkProgress?: { done: number; total: number } | null;
};

type Props = {
    alerts: Alert[];
    getLabel: (alert: Alert) => string;
    typeLabels: Record<AlertType, string>;
    /** Silencio vigente (depende del reloj, lo decide el gestor). */
    isSnoozed: (alert: Alert) => boolean;
    renderDetail: (alert: Alert) => ReactNode;
    actions: AlertListActions | null;
    busy: AlertListBusy;
    /** Aviso de canales: se pinta una sola vez encima de la lista. */
    channelsNotice?: ReactNode;
    /**
     * Búsqueda por ticker compartida con la bandeja de disparadas: el
     * gestor la eleva para que buscar un valor filtre también la
     * bandeja superior, no solo las reglas. Sin estas props la lista
     * conserva su búsqueda interna (otros montajes y tests).
     */
    query?: string;
    onQueryChange?: (query: string) => void;
};

const CHIP =
    'inline-flex min-h-11 items-center rounded-full border px-3 text-sm transition-colors sm:px-4';
const CHIP_ON = 'border-teal-500 bg-teal-500/10 text-teal-200';
const CHIP_OFF = 'border-gray-700 text-gray-300 hover:border-gray-500';

/** Diez valores para leer; hasta 50 para trabajar en lote sin romper grupos. */
const PAGE_SIZES = [DEFAULT_PAGE_SIZE, 25, 50] as const;

const LIST_FILTERS: readonly AlertListFilter[] = [
    'actionable', 'all', 'mine', 'automatic', 'fired', 'never_fired', 'snoozed',
    'price_above', 'price_below', 'price_change', 'news', 'earnings',
    'thesis_invalidation', 'ma_cross', 'combined',
];

/**
 * Estado de lectura en la URL (?q=&filter=&open=&groups=): recargar o
 * compartir el enlace conservaba ni la búsqueda ni lo desplegado, y con
 * cientos de reglas volver a encontrar lo que estabas mirando era el
 * trabajo entero otra vez. Se escribe con replaceState (sin navegación
 * ni remontaje: el foco y el scroll no se mueven) y se lee al montar.
 * Solo estos parámetros se tocan; el resto de la URL (symbol/type/value
 * del alta) queda intacto. La codificación (única, con lectura de los
 * enlaces antiguos doble codificados y sin lanzar ante un % suelto)
 * vive en lib/alerts/list-url-state.
 */
function readListUrlState(): {
    query: string; filter: AlertListFilter; openRows: Set<string>; openGroups: Set<string>;
} {
    const empty = { query: '', filter: 'actionable' as AlertListFilter, openRows: new Set<string>(), openGroups: new Set<string>() };
    if (typeof window === 'undefined' || !window.location.pathname.endsWith('/alerts')) return empty;
    const parsed = parseAlertListUrlState(window.location.search);
    return {
        query: parsed.query,
        filter: LIST_FILTERS.includes(parsed.filter as AlertListFilter) ? parsed.filter as AlertListFilter : 'actionable',
        openRows: parsed.openRows,
        openGroups: parsed.openGroups,
    };
}

function writeListUrlState(state: {
    query: string; filter: AlertListFilter; openRows: ReadonlySet<string>; openGroups: ReadonlySet<string>;
}) {
    if (typeof window === 'undefined' || !window.location.pathname.endsWith('/alerts')) return;
    const search = serializeAlertListUrlState(window.location.search, state);
    const url = `${window.location.pathname}${search}${window.location.hash}`;
    if (url !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
        window.history.replaceState(window.history.state, '', url);
    }
}

function groupCount(n: number, one: string, many: (n: number) => string): string {
    if (n === 0) return '';
    return n === 1 ? one : many(n);
}

function RowMenu({
    alert,
    label,
    snoozed,
    actions,
    busy,
}: {
    alert: Alert;
    label: string;
    snoozed: boolean;
    actions: AlertListActions;
    busy: AlertListBusy;
}) {
    const ti = useT();
    const [open, setOpen] = useState(false);
    const root = useRef<HTMLDivElement>(null);
    const trigger = useRef<HTMLButtonElement>(null);
    const menu = useRef<HTMLDivElement>(null);

    // Patron de menu APG: al abrir, el foco entra en el primer item (con
    // Tab a secas el lector anunciaba menu/menuitem sin la navegacion con
    // flechas que ese rol promete); Escape cierra y devuelve el foco al
    // boton que lo abrio, en vez de dejarlo en el body.
    useEffect(() => {
        if (open) menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not(:disabled)')?.focus();
    }, [open]);

    const onMenuKeyDown = (event: ReactKeyboardEvent) => {
        const items = Array.from(menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ?? []);
        if (!items.length) return;
        const index = items.indexOf(document.activeElement as HTMLButtonElement);
        const focus = (next: number) => {
            event.preventDefault();
            items[(next + items.length) % items.length]?.focus();
        };
        if (event.key === 'ArrowDown') focus(index + 1);
        else if (event.key === 'ArrowUp') focus(index - 1);
        else if (event.key === 'Home') focus(0);
        else if (event.key === 'End') focus(items.length - 1);
        else if (event.key === 'Tab') setOpen(false);
    };

    useEffect(() => {
        if (!open) return undefined;
        const onPointer = (event: MouseEvent) => {
            if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
        };
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') {
                setOpen(false);
                trigger.current?.focus();
            }
        };
        document.addEventListener('mousedown', onPointer);
        document.addEventListener('keydown', onKey);
        return () => {
            document.removeEventListener('mousedown', onPointer);
            document.removeEventListener('keydown', onKey);
        };
    }, [open]);

    const item = 'flex min-h-11 w-full items-center gap-2 rounded-md px-3 text-left text-sm text-gray-200 hover:bg-gray-800 disabled:opacity-50';
    const run = (fn: (alert: Alert) => void) => () => {
        setOpen(false);
        fn(alert);
    };

    return (
        <div ref={root} className="relative shrink-0">
            <button
                ref={trigger}
                type="button"
                aria-haspopup="menu"
                aria-expanded={open}
                aria-label={ti('alerts.view.menuAria', { label })}
                onClick={() => setOpen((value) => !value)}
                className="flex min-h-[72px] min-w-11 items-center justify-center text-gray-400 hover:text-gray-100"
            >
                <MoreHorizontal aria-hidden="true" className="h-5 w-5" />
            </button>
            {open ? (
                <div
                    ref={menu}
                    onKeyDown={onMenuKeyDown}
                    role="menu"
                    aria-label={ti('alerts.view.menuEllipsis')}
                    className="absolute right-0 top-[calc(100%-8px)] z-20 w-56 rounded-lg border border-gray-700 bg-surface-2 p-1 shadow-lg"
                >
                    {canEditAlert(alert) ? (
                        <button
                            type="button"
                            role="menuitem"
                            className={item}
                            aria-label={ti('alerts.list.editAria', { label })}
                            onClick={run(actions.onEdit)}
                        >
                            <Pencil aria-hidden="true" className="h-4 w-4" />
                            {ti('alerts.list.edit')}
                        </button>
                    ) : null}
                    {snoozed ? (
                        <button
                            type="button"
                            role="menuitem"
                            className={item}
                            disabled={busy.snoozing === alert._id}
                            onClick={run(actions.onReactivate)}
                        >
                            <BellRing aria-hidden="true" className="h-4 w-4" />
                            {ti('alerts.list.reactivate')}
                        </button>
                    ) : (
                        <button
                            type="button"
                            role="menuitem"
                            className={item}
                            disabled={busy.snoozing === alert._id}
                            onClick={run(actions.onSnooze)}
                        >
                            <BellOff aria-hidden="true" className="h-4 w-4" />
                            {ti('alerts.list.snooze')}
                        </button>
                    )}
                    <button
                        type="button"
                        role="menuitem"
                        className={`${item} text-red-300`}
                        disabled={busy.deleting === alert._id}
                        aria-label={ti('alerts.list.deleteAria', { label })}
                        onClick={run((target) => {
                            // El ítem desaparece al cerrar su menú; el disparador de la fila permanece.
                            trigger.current?.focus({ preventScroll: true });
                            actions.onDelete(target);
                        })}
                    >
                        <Trash2 aria-hidden="true" className="h-4 w-4" />
                        {ti('common.actions.delete')}
                    </button>
                </div>
            ) : null}
        </div>
    );
}

function AlertRow({
    alert,
    duplicates = 0,
    props,
    expanded,
    onToggle,
    selectable = false,
    selected = false,
    onSelect,
}: {
    alert: Alert;
    /** Copias idénticas plegadas en esta fila (0 = única). */
    duplicates?: number;
    props: Props;
    expanded: boolean;
    onToggle: () => void;
    /** Checkbox de selección en lote (solo cuando hay acciones en lote). */
    selectable?: boolean;
    selected?: boolean;
    onSelect?: (value: boolean) => void;
}) {
    const ti = useT();
    const f = useFormat();
    const label = props.getLabel(alert);
    const snoozed = props.isSnoozed(alert);
    const firedNow = isCurrentlyTriggeredAlert(alert);
    const detailId = `alert-detail-${alert._id}`;
    // Estado ACTUAL: silenciada, disparada en la última evaluación,
    // pausada o activa. Que disparara alguna vez es histórico (contador
    // y filtro lo dicen así) y no tiñe la fila de «Disparada» para siempre.
    const status = snoozed ? ti('alerts.list.snoozedUntil', { date: f.formatUserDate(alert.snoozedUntil) }) : firedNow ? ti('alerts.view.statusFired') : !alert.isActive ? ti('alerts.view.statusPaused') : ti('alerts.view.statusActive');
    const tone = snoozed
        ? 'border-gray-700 text-gray-300'
        : firedNow
          ? 'border-teal-700 text-teal-300'
          : 'border-gray-700 text-gray-400';
    return (
        <li
            data-testid="alert-row"
            className="rounded-lg border border-gray-700/50 bg-surface-2"
        >
            <div className="flex items-stretch">
                {selectable ? (
                    <label className="flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center self-center">
                        <input
                            type="checkbox"
                            checked={selected}
                            onChange={(event) => onSelect?.(event.target.checked)}
                            aria-label={ti('alerts.view.selectRowAria', { label })}
                            className="size-5 shrink-0 accent-teal-500"
                        />
                    </label>
                ) : null}
                <button
                    type="button"
                    aria-expanded={expanded}
                    aria-controls={detailId}
                    aria-label={ti('alerts.view.rowOpenAria', { label })}
                    onClick={onToggle}
                    className="flex min-h-[72px] min-w-0 flex-1 items-center gap-2 px-3 py-2 text-left"
                >
                    <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-semibold text-gray-100">{alert.symbol}</span>
                            <span className={`rounded-full border px-2 py-0.5 text-xs ${tone}`}>{status}</span>
                            {duplicates ? <span className="rounded-full border border-gray-700 px-2 py-0.5 text-xs text-gray-400">{ti('alerts.view.duplicateCount', { count: duplicates + 1 })}</span> : null}
                        </span>
                        <span className="mt-0.5 line-clamp-2 block break-words text-xs text-gray-400 tabular-nums">{label}</span>
                    </span>
                    <ChevronDown
                        aria-hidden="true"
                        className={`h-4 w-4 shrink-0 text-gray-500 transition-transform ${expanded ? 'rotate-180' : ''}`}
                    />
                </button>
                {props.actions ? <RowMenu alert={alert} label={label} snoozed={snoozed} actions={props.actions} busy={props.busy} /> : null}
            </div>
            {expanded ? (
                <div id={detailId} className="border-t border-gray-800 px-3 py-3">
                    {props.renderDetail(alert)}
                </div>
            ) : null}
        </li>
    );
}

/**
 * Lista compacta de reglas: resumen, filtros, buscador por ticker, grupos por
 * valor, disparadas primero y 50 por página. Una fila mide ~72 px en móvil; el
 * detalle y las acciones salen al expandir o desde el menú ⋯. Con ~793 reglas,
 * 10 por página eran 58 páginas impracticables: 50 por página + selección en
 * lote (pausar/eliminar seleccionadas) + filtro «sin disparar nunca».
 */
export function AlertsList(props: Props) {
    const ti = useT();
    const { alerts, isSnoozed } = props;
    const [initialUrlState] = useState(readListUrlState);
    const [filter, setFilter] = useState<AlertListFilter>(initialUrlState.filter);
    const [internalQuery, setInternalQuery] = useState(initialUrlState.query);
    const query = props.query ?? internalQuery;
    const setQuery = (value: string) => {
        setInternalQuery(value);
        props.onQueryChange?.(value);
    };
    const [page, setPage] = useState(1);
    const [pageSize, setPageSize] = useState<number>(DEFAULT_PAGE_SIZE);
    const listRef = useRef<HTMLUListElement>(null);
    const focusAfterPaging = useRef(false);
    const [openRows, setOpenRows] = useState<Set<string>>(initialUrlState.openRows);
    const [openGroups, setOpenGroups] = useState<Set<string>>(initialUrlState.openGroups);
    // Al buscar otro ticker, los grupos desplegados del valor anterior
    // quedaban residuales en la URL (?q=SAN&groups=group:ASTS): al
    // quitar la búsqueda reaparecía desplegado un grupo que ya no
    // estabas mirando. Cambiar la búsqueda repliega los grupos; el
    // enlace compartido con q+groups del mismo valor se respeta al
    // montar porque solo se actúa cuando la búsqueda CAMBIA.
    const previousQuery = useRef(query);
    useEffect(() => {
        if (previousQuery.current === query) return;
        previousQuery.current = query;
        setOpenGroups((groups) => (groups.size ? new Set<string>() : groups));
    }, [query]);
    useEffect(() => {
        writeListUrlState({ query, filter, openRows, openGroups });
    }, [query, filter, openRows, openGroups]);
    /** Reglas seleccionadas para el lote: ids, así la selección sobrevive al
     * cambio de página y de filtro; las acciones resuelven contra `alerts`. */
    const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());

    const types = useMemo(() => presentAlertTypes(alerts), [alerts]);
    const rulesHeadingId = useId();
    const typeLabels: Record<AlertListKind, string> = {
        ...props.typeLabels,
        thesis_invalidation: ti('alerts.view.filterThesis'),
        ma_cross: ti('alerts.compound.modeCross'),
        combined: ti('alerts.compound.modeCombined'),
    };
    const origins = useMemo(() => alertOriginCounts(alerts), [alerts]);
    /**
     * Cabecera y pie comparten la misma base: `visible` son las reglas tras
     * filtro/búsqueda y `entries` esas mismas reglas agrupadas por valor
     * (una entrada por valor). Antes la cabecera contaba todas las reglas
     * sin filtrar (alerts.length, p. ej. 793) y el pie las entradas
     * agrupadas filtradas (entries.length, p. ej. 571): dos cifras distintas
     * en la misma pantalla sin explicar la unidad.
     */
    const visible = useMemo(() => filterAlerts(alerts, filter, query, isSnoozed), [alerts, filter, query, isSnoozed]);
    const entries = useMemo<AlertListEntry[]>(() => groupAlertEntries(sortFiredFirst(visible, isSnoozed)), [visible, isSnoozed]);
    const visibleCount = visible.length;
    const firedCount = visible.filter(hasFiredEver).length;
    // El desglose por origen de la cabecera cuenta las MISMAS reglas que el
    // total y las disparadas (las filtradas): contando todas, buscar un
    // ticker dejaba «3 reglas · 1 disparada · 5 tuyas · 700 automáticas»,
    // una suma que no cuadraba con nada de la pantalla. `origins` sin
    // filtrar solo decide si los chips de origen existen.
    const visibleOrigins = useMemo(() => alertOriginCounts(visible), [visible]);
    const slice = useMemo(() => paginateItems(entries, page, pageSize), [entries, page, pageSize]);
    // «Accionables» también es un filtro: la cabecera declara cuántas
    // automáticas quedan plegadas («X de 726 reglas») en vez de fingir
    // que el total es el subconjunto visible.
    const filtered = filter !== 'all' || query.trim() !== '';

    // Solo Anterior/Siguiente mueven el foco. La búsqueda y el selector de
    // tamaño conservan su teclado aunque reinicien o reajusten la página.
    useEffect(() => {
        if (!focusAfterPaging.current) return;
        focusAfterPaging.current = false;
        listRef.current?.focus({ preventScroll: true });
        listRef.current?.scrollIntoView?.({ block: 'start' });
    }, [slice.page]);

    /** Lote solo si el gestor ofrece al menos una acción en lote. */
    const bulkEnabled = props.actions?.onBulkSnooze !== undefined || props.actions?.onBulkDelete !== undefined;
    const selectedAlerts = useMemo(
        () => alerts.filter((alert) => selected.has(alert._id)),
        [alerts, selected],
    );
    const selectedCount = selectedAlerts.length;
    /** Reglas de la página visible (un grupo aporta todas sus reglas). */
    const pageAlerts = useMemo(
        // Con copias plegadas: «seleccionar página» y su contador cuentan
        // las reglas reales, no solo representantes (la copia oculta
        // seguía disparando tras el lote sobre la visible).
        () => slice.items.flatMap((entry) => entryRules(entry)),
        [slice.items],
    );
    const pageSelectedCount = pageAlerts.filter((alert) => selected.has(alert._id)).length;
    const allPageSelected = pageAlerts.length > 0 && pageSelectedCount === pageAlerts.length;

    const setRulesSelected = (rules: Alert[], value: boolean) => {
        setSelected((prev) => {
            const next = new Set(prev);
            for (const rule of rules) {
                if (value) next.add(rule._id);
                else next.delete(rule._id);
            }
            return next;
        });
    };
    /**
     * La selección se limpia al lanzar el lote: el gestor recarga la lista y
     * las reglas ya no son las mismas; si la acción falla, el toast trae el
     * reintento y el usuario vuelve a seleccionar.
     */
    const runBulkSnooze = () => {
        if (selectedCount === 0) return;
        props.actions?.onBulkSnooze?.(selectedAlerts);
        setSelected(new Set());
    };
    const runBulkDelete = () => {
        if (selectedCount === 0) return;
        // No limpiar aquí (A14): el gestor abre un diálogo de confirmación
        // y si el usuario cancela, la selección debe seguir ahí. Si confirma
        // y borra, las reglas desaparecen de `alerts` y la selección resuelta
        // queda vacía sola; si el borrado falla, se puede reintentar.
        props.actions?.onBulkDelete?.(selectedAlerts);
    };

    const toggle = (set: Set<string>, key: string) => {
        const next = new Set(set);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        return next;
    };
    const choose = (value: AlertListFilter) => {
        setFilter(value);
        setPage(1);
    };

    // «X alertas en Y valores»: el sufijo de grupos solo aparece cuando
    // agrupar colapsa algo (entries.length < visibleCount); sin agrupar la
    // cabecera no cambia («2 alertas», como espera lote47-alerts-list). El
    // pie («Filas {from}-{to} de {total} valores») ya contaba entradas, así
    // que ahora su {total} es el mismo Y de la cabecera.
    const groupsSuffix =
        entries.length < visibleCount
            ? ` ${entries.length === 1 ? ti('alerts.view.totalGroupsOne') : ti('alerts.view.totalGroups', { groups: entries.length })}`
            : '';
    // Con filtro/búsqueda el contador no sustituye al total global: se
    // declaran los dos («2 de 4 reglas en 1 valor (con el filtro
    // aplicado)»). Solo el filtrado hacía creer que las demás reglas
    // habían desaparecido. Sin filtro, o si el filtro lo deja todo, el
    // total de siempre.
    const total = filtered && visibleCount < alerts.length
        ? `${ti('alerts.view.totalFiltered', { visible: visibleCount, total: alerts.length })}${groupsSuffix} ${ti('alerts.view.filteredNote')}`
        : visibleCount === 1 ? ti('alerts.view.totalOne') : `${ti('alerts.view.total', { total: visibleCount })}${groupsSuffix}`;
    const fired = firedCount === 1 ? ti('alerts.view.firedOne') : ti('alerts.view.fired', { fired: firedCount });
    // Desglose por origen de las MISMAS reglas filtradas que el total:
    // mine + automatic + unknown = visibleCount siempre. Omitir las
    // heredadas sin origen dejaba una suma menor que el total al filtrar
    // (p. ej. «10 reglas · 3 tuyas · 5 automáticas»), y pintar un 0 del
    // origen excluido por el propio chip era ruido incoherente.
    const originParts = visibleCount > 1 ? [
        visibleOrigins.mine > 0 ? ti(visibleOrigins.mine === 1 ? 'alerts.view.originMineOne' : 'alerts.view.originMine', { mine: visibleOrigins.mine }) : null,
        visibleOrigins.automatic > 0 ? ti(visibleOrigins.automatic === 1 ? 'alerts.view.originAutomaticOne' : 'alerts.view.originAutomatic', { automatic: visibleOrigins.automatic }) : null,
        visibleOrigins.unknown > 0 ? ti(visibleOrigins.unknown === 1 ? 'alerts.view.originUnknownOne' : 'alerts.view.originUnknown', { unknown: visibleOrigins.unknown }) : null,
    ].filter(Boolean) : [];
    const originSummary = originParts.length > 0 ? ` · ${originParts.join(' · ')}` : '';
    const chip = (value: AlertListFilter, text: string) => (
        <button
            key={value}
            type="button"
            aria-pressed={filter === value}
            onClick={() => choose(value)}
            className={`${CHIP} ${filter === value ? CHIP_ON : CHIP_OFF}`}
        >
            {text}
        </button>
    );

    return (
        <section className="space-y-3" aria-labelledby={rulesHeadingId}>
            <h3 id={rulesHeadingId} className="text-base font-semibold text-gray-100">{ti('alerts.view.rulesHeading')}</h3>
            <p className="flex flex-wrap items-baseline gap-x-1 text-sm tabular-nums text-gray-300" data-testid="alerts-summary">
                <strong className="text-base font-semibold text-gray-100">{total}</strong>
                {' · '}{fired}{originSummary}
            </p>
            {props.channelsNotice}
            <div role="group" aria-label={ti('alerts.view.filterAria')} className="flex flex-wrap gap-2">
                {chip('actionable', ti('alerts.view.filterActionable'))}
                {chip('all', ti('alerts.view.filterAll'))}
                {origins.mine > 0 ? chip('mine', ti('alerts.view.filterMine')) : null}
                {origins.automatic > 0 ? chip('automatic', ti('alerts.view.filterAutomatic')) : null}
                {chip('fired', ti('alerts.view.filterFired'))}
                {chip('never_fired', ti('alerts.view.filterNeverFired'))}
                {chip('snoozed', ti('alerts.view.filterSnoozed'))}
                {types.map((type) => chip(type, typeLabels[type]))}
            </div>
            <div className="flex flex-wrap items-end gap-3">
                <div className="min-w-0 flex-[1_1_10rem]">
                    <label htmlFor="alerts-ticker-search" className="sr-only">
                        {ti('alerts.view.searchLabel')}
                    </label>
                    <Input
                        id="alerts-ticker-search"
                        type="search"
                        value={query}
                        placeholder={ti('alerts.view.searchPlaceholder')}
                        autoComplete="off"
                        className="min-h-11"
                        onChange={(event) => {
                            setQuery(event.target.value);
                            setPage(1);
                        }}
                    />
                </div>
                {entries.length > DEFAULT_PAGE_SIZE ? (
                    <label className="flex min-h-11 items-center gap-2 text-sm text-gray-300">
                        {ti('alerts.view.pageSize')}
                        <select
                            className="min-h-11 min-w-16 rounded-lg border border-gray-700 bg-gray-900 px-2 text-base text-gray-100 focus-visible:outline-2 focus-visible:outline-teal-400"
                            value={pageSize}
                            onChange={(event) => {
                                const next = Number(event.target.value);
                                // Mantener a la vista el primer valor actual. No reiniciar
                                // filtros, grupos desplegados ni selección al cambiar el corte.
                                setPage(Math.floor((slice.from - 1) / next) + 1);
                                setPageSize(next);
                            }}
                        >
                            {PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
                        </select>
                    </label>
                ) : null}
            </div>

            {bulkEnabled && entries.length > 0 ? (
                <div className="flex flex-wrap items-center gap-2">
                    <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm text-gray-300">
                        <input
                            type="checkbox"
                            checked={allPageSelected}
                            ref={(node) => {
                                if (node) node.indeterminate = pageSelectedCount > 0 && !allPageSelected;
                            }}
                            onChange={(event) => setRulesSelected(pageAlerts, event.target.checked)}
                            aria-label={ti('alerts.view.selectPageAria')}
                            className="size-5 shrink-0"
                        />
                        {ti('alerts.view.selectPage')}
                    </label>
                    {props.busy.bulkProgress ? (
                        <span className="text-sm text-gray-300" role="status">
                            {ti('alerts.view.bulkProgress', { done: props.busy.bulkProgress.done, total: props.busy.bulkProgress.total })}
                        </span>
                    ) : null}
                    {selectedCount > 0 ? (
                        <>
                            <span className="text-sm text-gray-200" role="status">
                                {ti('alerts.view.selectedCount', { count: selectedCount })}
                            </span>
                            {props.actions?.onBulkSnooze ? (
                                <button
                                    type="button"
                                    disabled={props.busy.bulk}
                                    onClick={runBulkSnooze}
                                    className="inline-flex min-h-11 items-center rounded-lg border border-gray-600 px-3 text-sm text-gray-200 hover:border-gray-500 disabled:opacity-50"
                                >
                                    {ti('alerts.view.bulkSnooze')}
                                </button>
                            ) : null}
                            {props.actions?.onBulkDelete ? (
                                <button
                                    type="button"
                                    disabled={props.busy.bulk}
                                    onClick={runBulkDelete}
                                    className="inline-flex min-h-11 items-center rounded-lg border border-red-800 px-3 text-sm text-red-300 hover:border-red-700 disabled:opacity-50"
                                >
                                    {ti('alerts.view.bulkDelete')}
                                </button>
                            ) : null}
                            <button
                                type="button"
                                onClick={() => setSelected(new Set())}
                                className="inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-200 hover:underline"
                            >
                                {ti('alerts.view.clearSelection')}
                            </button>
                        </>
                    ) : null}
                </div>
            ) : null}

            {entries.length === 0 ? (
                <div className="rounded-lg border border-gray-800 p-4 text-sm text-gray-400" role="status">
                    <p>{ti('alerts.view.noMatch')}</p>
                    {filtered ? (
                        <button
                            type="button"
                            className="mt-2 inline-flex min-h-11 items-center text-teal-300 hover:underline"
                            onClick={() => {
                                setFilter('all');
                                setQuery('');
                                setPage(1);
                            }}
                        >
                            {ti('alerts.view.clearFilters')}
                        </button>
                    ) : null}
                </div>
            ) : (
                <>
                    <ul
                        ref={listRef}
                        tabIndex={-1}
                        aria-label={ti('alerts.view.paginationLabel')}
                        aria-describedby="alerts-showing"
                        className="scroll-mt-24 space-y-2 rounded-lg focus-visible:outline-2 focus-visible:outline-teal-400"
                        data-testid="alert-list"
                    >
                        {slice.items.map((entry) => {
                            if (entry.kind === 'single') {
                                return (
                                    <AlertRow
                                        key={entry.key}
                                        alert={entry.alert}
                                        duplicates={entry.duplicates}
                                        props={props}
                                        expanded={openRows.has(entry.alert._id)}
                                        onToggle={() => setOpenRows((prev) => toggle(prev, entry.alert._id))}
                                        selectable={bulkEnabled}
                                        selected={entryRules(entry).every((rule) => selected.has(rule._id))}
                                        onSelect={(value) => setRulesSelected(entryRules(entry), value)}
                                    />
                                );
                            }
                            const groupRules = entryRules(entry);
                            const groupAllSelected = groupRules.every((rule) => selected.has(rule._id));
                            return (
                                <li key={entry.key} data-testid="alert-group" className="rounded-lg border border-gray-700/50 bg-surface-1">
                                    <div className="flex items-stretch">
                                        {bulkEnabled ? (
                                            <label className="flex min-h-11 min-w-11 shrink-0 cursor-pointer items-center justify-center self-center">
                                                <input
                                                    type="checkbox"
                                                    checked={groupAllSelected}
                                                    onChange={(event) => setRulesSelected(groupRules, event.target.checked)}
                                                    aria-label={ti('alerts.view.selectGroupAria', { count: groupRuleCount(entry), symbol: entry.symbol })}
                                                    className="size-5 shrink-0 accent-teal-500"
                                                />
                                            </label>
                                        ) : null}
                                        <button
                                            type="button"
                                            aria-expanded={openGroups.has(entry.key)}
                                            aria-label={ti('alerts.view.groupOpenAria', { count: groupRuleCount(entry), symbol: entry.symbol })}
                                            aria-describedby={`alert-group-summary-${entry.key}`}
                                            onClick={() => setOpenGroups((prev) => toggle(prev, entry.key))}
                                            className="flex min-h-[72px] min-w-0 flex-1 items-center justify-between gap-2 px-3 py-2 text-left"
                                        >
                                            <span id={`alert-group-summary-${entry.key}`} className="text-sm font-semibold text-gray-100">
                                                {[
                                                    ti('alerts.view.groupTitle', { symbol: entry.symbol, count: groupRuleCount(entry) }),
                                                    groupTypeCounts(entry).map(({ kind, count }) => `${typeLabels[kind]} ×${count}`).join(' · '),
                                                    groupCount(groupRules.filter(hasFiredEver).length, ti('alerts.view.groupFiredOne', { count: 1 }), (n) => ti('alerts.view.groupFiredMany', { count: n })),
                                                    groupCount(groupRules.filter(isSnoozed).length, ti('alerts.view.groupSnoozedOne', { count: 1 }), (n) => ti('alerts.view.groupSnoozedMany', { count: n })),
                                                ]
                                                    .filter(Boolean)
                                                    .join(' · ')
                                                    .replace(/(\d+) /g, '$1\u00a0')}
                                            </span>
                                            <ChevronDown
                                                aria-hidden="true"
                                                className={`h-4 w-4 shrink-0 text-gray-500 transition-transform ${openGroups.has(entry.key) ? 'rotate-180' : ''}`}
                                            />
                                        </button>
                                    </div>
                                    {openGroups.has(entry.key) ? (
                                        <ul className="space-y-2 border-t border-gray-800 p-2">
                                            {entry.alerts.map((item) => { const { alert, duplicates } = item; return (
                                                <AlertRow
                                                    key={alert._id}
                                                    alert={alert}
                                                    duplicates={duplicates}
                                                    props={props}
                                                    expanded={openRows.has(alert._id)}
                                                    onToggle={() => setOpenRows((prev) => toggle(prev, alert._id))}
                                                    selectable={bulkEnabled}
                                                    selected={dedupedRules(item).every((rule) => selected.has(rule._id))}
                                                    onSelect={(value) => setRulesSelected(dedupedRules(item), value)}
                                                />
                                            ); })}
                                        </ul>
                                    ) : null}
                                </li>
                            );
                        })}
                    </ul>
                    <p className="text-xs text-gray-500" id="alerts-showing" data-testid="alerts-showing" aria-live="polite" aria-atomic="true">
                        {entries.length === 1 ? ti('alerts.view.showingOne') : ti('alerts.view.showing', { from: slice.from, to: slice.to, total: entries.length })}
                    </p>
                    <Pagination
                        page={slice.page}
                        pages={slice.pages}
                        onPageChange={(next) => {
                            focusAfterPaging.current = true;
                            setPage(next);
                        }}
                        label={ti('alerts.view.paginationLabel')}
                    />
                </>
            )}
        </section>
    );
}

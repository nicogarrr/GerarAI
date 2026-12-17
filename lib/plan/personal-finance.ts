/**
 * Gastos y ahorro (finanzas personales) — tipos y normalización del contrato
 * GET /api/plan/personal-finance?from&to.
 *
 * El backend se desarrolla en paralelo: la normalización acepta los alias
 * razonables de cada campo (settings/monthly/entries/sankey) y deja un único
 * modelo para la UI. Los importes del summary llegan con los nombres exactos
 * del contrato y se leen tal cual.
 */

export interface PersonalFinanceSettings {
    /** Saldo fuera del bróker (cuentas corrientes/ahorro), separado de la cartera. */
    cashOutsideBroker: number | null;
    essentialMonthlyExpenses: number | null;
    /** Meses de colchón objetivo, 0–24. */
    cushionMonths: number | null;
    /** Fecha a la que está confirmado el saldo (YYYY-MM-DD). */
    balanceAsOf: string | null;
    pendingReviewed?: boolean;
    currency: string;
}

export interface FinanceHorizon {
    end: string;
    pendingExpenses: number | null;
    available: number | null;
}

export interface FinanceCapacity {
    today: string;
    reviewed: boolean;
    week: FinanceHorizon;
    month: FinanceHorizon;
}

/** Totales del backend: null = no calculable (sin FX o sin saldo), nunca 0. */
export interface PersonalFinanceSummary {
    income: number | null;
    expenses: number | null;
    essentialExpenses: number | null;
    nonessentialExpenses: number | null;
    savings: number | null;
    cushionTarget: number | null;
    availableToInvest: number | null;
    capacity?: FinanceCapacity | null;
    planPendingCurrentPeriod: number | null;
    shortfall: number | null;
    contributions: number | null;
    withdrawals: number | null;
    netContributions: number | null;
    remainder: number | null;
    currency: string;
}

export interface PersonalFinanceMonth {
    month: string;
    income: number | null;
    expenses: number | null;
    savings: number | null;
    /** Aportaciones netas del mes (aportaciones − retiradas). */
    contributions: number | null;
    net: number | null;
}

export type PersonalFinanceEntryKind = 'income' | 'expense';

export interface PersonalFinanceEntry {
    id: string;
    kind: PersonalFinanceEntryKind;
    category: string;
    essential: boolean;
    pending?: boolean;
    date: string;
    amount: number;
    currency: string | null;
    note: string;
}

export interface SankeyFlow {
    id: string;
    label: string;
    value: number;
}

export interface PersonalFinanceData {
    settings: PersonalFinanceSettings;
    summary: PersonalFinanceSummary;
    monthly: PersonalFinanceMonth[];
    /** Flujos desde ingresos; sin doble conteo de la inversión. */
    flows: SankeyFlow[];
    /** Retiradas netas que entran como fuente extra del Sankey (0 si no hay). */
    withdrawalsFlow: number;
    /** Exceso de gastos/aportaciones sobre ingresos, del saldo previo (0 si no hay). */
    deficitFlow: number;
    entries: PersonalFinanceEntry[];
}

type Record_ = Record<string, unknown>;

function record(value: unknown): Record_ {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record_)
        : {};
}

function num(value: unknown): number | null {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    if (typeof value === 'string' && value.trim()) {
        const parsed = Number(value.replace(',', '.'));
        if (Number.isFinite(parsed)) return parsed;
    }
    return null;
}

function pick(source: Record_, keys: string[]): unknown {
    for (const key of keys) {
        if (source[key] !== undefined && source[key] !== null) return source[key];
    }
    return undefined;
}

function pickNum(source: Record_, keys: string[]): number | null {
    return num(pick(source, keys));
}

function pickStr(source: Record_, keys: string[]): string | null {
    const value = pick(source, keys);
    return typeof value === 'string' && value.trim() ? value.trim() : null;
}

export function normalizeSettings(raw: unknown): PersonalFinanceSettings {
    const s = record(raw);
    const confirmedAt = pickStr(s, ['balance_confirmed_at', 'confirmed_at', 'balance_confirmation_date']);
    return {
        cashOutsideBroker: pickNum(s, [
            'cash_outside_broker', 'outside_broker_balance', 'balance_outside_broker',
            'cash_balance', 'bank_balance', 'balance',
        ]),
        essentialMonthlyExpenses: pickNum(s, [
            'essential_monthly', 'essential_monthly_expenses',
            'monthly_essential_expenses', 'essential_expenses_monthly',
            'essential_expenses',
        ]),
        cushionMonths: pickNum(s, ['cushion_months', 'cushion_months_target', 'target_cushion_months']),
        balanceAsOf: (pickStr(s, ['balance_date', 'balance_as_of', 'as_of']) ?? confirmedAt)?.slice(0, 10) ?? null,
        pendingReviewed: s.pending_reviewed === true,
        currency: (pickStr(s, ['currency']) ?? 'EUR').toUpperCase(),
    };
}

function normalizeCapacity(raw: unknown): FinanceCapacity | null {
    const c = record(raw);
    const parts = (value: unknown): FinanceHorizon | null => {
        const p = record(value);
        return typeof p.end === 'string' && isValidDateString(p.end) ? {
            end: p.end,
            pendingExpenses: pickNum(p, ['pending_expenses']),
            available: pickNum(p, ['available']),
        } : null;
    };
    const week = parts(c.week);
    const month = parts(c.month);
    if (typeof c.today !== 'string' || !isValidDateString(c.today) || !week || !month) return null;
    const reviewed = c.reviewed === true;
    return { today: c.today, reviewed, week: reviewed ? week : {...week, available: null},
        month: reviewed ? month : {...month, available: null} };
}

export function normalizeSummary(raw: unknown, fallbackCurrency = 'EUR'): PersonalFinanceSummary {
    const s = record(raw);
    // Sin derivaciones en cliente: un total ausente o null se queda null
    // (sin FX / sin saldo declarado), nunca se pinta como 0.
    return {
        income: pickNum(s, ['income']),
        expenses: pickNum(s, ['expenses']),
        essentialExpenses: pickNum(s, ['essential_expenses']),
        nonessentialExpenses: pickNum(s, ['nonessential_expenses', 'non_essential_expenses']),
        savings: pickNum(s, ['savings']),
        cushionTarget: pickNum(s, ['cushion_target']),
        availableToInvest: pickNum(s, ['available_to_invest']),
        capacity: normalizeCapacity(s.capacity),
        planPendingCurrentPeriod: pickNum(s, ['plan_pending_current_period', 'plan_pending']),
        shortfall: pickNum(s, ['shortfall']),
        contributions: pickNum(s, ['contributions']),
        withdrawals: pickNum(s, ['withdrawals']),
        netContributions: pickNum(s, ['net_contributions']),
        remainder: pickNum(s, ['remainder']),
        currency: (pickStr(s, ['currency']) ?? fallbackCurrency).toUpperCase(),
    };
}

export function normalizeMonthly(raw: unknown): PersonalFinanceMonth[] {
    if (!Array.isArray(raw)) return [];
    return raw
        .map((item) => {
            const m = record(item);
            const contributions = pickNum(m, ['contributions']);
            const withdrawals = pickNum(m, ['withdrawals']);
            return {
                month: pickStr(m, ['month', 'period', 'date'])?.slice(0, 7) ?? '',
                income: pickNum(m, ['income']),
                expenses: pickNum(m, ['expenses']),
                savings: pickNum(m, ['savings']),
                // «Aportado» del mes es el neto: si el backend manda ambas
                // patas, se restan; sin retiradas conocidas no se inventa.
                contributions: contributions !== null && withdrawals !== null
                    ? contributions - withdrawals
                    : contributions,
                net: pickNum(m, ['net', 'remainder', 'net_savings']),
            };
        })
        .filter((m) => m.month)
        .sort((a, b) => a.month.localeCompare(b.month));
}

export function normalizeEntries(raw: unknown): PersonalFinanceEntry[] {
    if (!Array.isArray(raw)) return [];
    return raw
        .map((item, index) => {
            const e = record(item);
            const kindRaw = pickStr(e, ['kind', 'type', 'entry_type'])?.toLowerCase();
            const amount = pickNum(e, ['amount']) ?? 0;
            const kind: PersonalFinanceEntryKind =
                kindRaw === 'income' || kindRaw === 'ingreso' || (kindRaw == null && amount < 0)
                    ? 'income'
                    : 'expense';
            return {
                id: String(pick(e, ['id']) ?? `entry-${index}`),
                kind,
                category: pickStr(e, ['category']) ?? '',
                essential: pick(e, ['essential', 'is_essential']) === true,
                pending: e.pending === true,
                date: pickStr(e, ['date', 'entry_date'])?.slice(0, 10) ?? '',
                amount: Math.abs(amount),
                currency: pickStr(e, ['currency'])?.toUpperCase() ?? null,
                note: pickStr(e, ['note', 'description']) ?? '',
            };
        })
        .sort((a, b) => b.date.localeCompare(a.date));
}

/** Etiquetas conocidas del Sankey del backend → clave i18n estable. */
const FLOW_ID_ALIASES: Record<string, string> = {
    essential: 'essential', essential_expenses: 'essential',
    nonessential: 'nonessential', non_essential: 'nonessential',
    nonessential_expenses: 'nonessential',
    cushion: 'cushion', savings: 'cushion', cushion_savings: 'cushion',
    contributions: 'contributions', net_contributions: 'contributions',
    investment: 'contributions',
    remainder: 'remainder', other: 'other', others: 'other',
    withdrawals: 'withdrawals',
    deficit: 'deficit',
};

export function flowIdFromLabel(label: string): string {
    const key = label.trim().toLowerCase();
    return FLOW_ID_ALIASES[key] ?? key.replace(/\s+/g, '_');
}

/**
 * Flujos del Sankey: se prefiere el sankey del backend (él garantiza que la
 * inversión no se cuenta dos veces); sin él se derivan del summary con la
 * misma regla: aportaciones netas una sola vez y el colchón es el ahorro que
 * no fue a aportaciones ni quedó como resto.
 */
export function normalizeFlows(rawSankey: unknown, summary: PersonalFinanceSummary): { flows: SankeyFlow[]; withdrawals: number; deficit: number } {
    const sankey = record(rawSankey);
    const nodes = Array.isArray(sankey.nodes) ? sankey.nodes : [];
    const links = Array.isArray(sankey.links) ? sankey.links : [];
    const nodeLabel = (ref: unknown): string => {
        if (typeof ref === 'number') {
            const node = record(nodes[ref]);
            return pickStr(node, ['label', 'name', 'id']) ?? '';
        }
        const byId = nodes.map(record).find((n) => String(n.id) === String(ref));
        return pickStr(byId ?? {}, ['label', 'name']) ?? String(ref ?? '');
    };
    const fromLinks: SankeyFlow[] = [];
    let withdrawals = 0;
    let deficit = 0;
    for (const link of links) {
        const l = record(link);
        const value = pickNum(l, ['value', 'amount']) ?? 0;
        if (value <= 0) continue;
        const targetLabel = nodeLabel(pick(l, ['target', 'to']));
        const sourceLabel = nodeLabel(pick(l, ['source', 'from']));
        // Solo el primer nivel (desde ingresos): niveles internos duplicarían.
        const sourceRef = pick(l, ['source', 'from']);
        const sourceId = typeof sourceRef === 'string' ? flowIdFromLabel(sourceRef) : flowIdFromLabel(sourceLabel);
        const targetRefEarly = pick(l, ['target', 'to']);
        const targetIdEarly = typeof targetRefEarly === 'string'
            ? flowIdFromLabel(targetRefEarly)
            : flowIdFromLabel(targetLabel);
        if (sourceId === 'withdrawals' && targetIdEarly === 'income') {
            withdrawals += value;
            continue;
        }
        if (sourceId === 'deficit' && targetIdEarly === 'income') {
            deficit += value;
            continue;
        }
        if (sourceLabel && sourceId !== 'income') continue;
        if (!targetLabel || flowIdFromLabel(targetLabel) === 'income') continue;
        const targetRef = pick(l, ['target', 'to']);
        const targetId = typeof targetRef === 'string' && FLOW_ID_ALIASES[targetRef.toLowerCase()]
            ? FLOW_ID_ALIASES[targetRef.toLowerCase()]
            : flowIdFromLabel(targetLabel);
        fromLinks.push({ id: targetId, label: targetLabel, value });
    }
    // Sankey presente aunque venga vacío (totales sin FX): no se deriva un
    // diagrama parcial desde el summary.
    if (Array.isArray(sankey.links) || Array.isArray(sankey.nodes)) {
        return { flows: groupFlows(fromLinks), withdrawals, deficit };
    }
    if (summary.income === null || summary.essentialExpenses === null
        || summary.nonessentialExpenses === null || summary.savings === null
        || summary.netContributions === null || summary.remainder === null) {
        return { flows: [], withdrawals: 0, deficit: 0 };
    }

    const contributions = Math.max(0, summary.netContributions);
    const remainder = Math.max(0, summary.remainder);
    const cushion = Math.max(0, summary.savings - contributions - remainder);
    return {
        flows: groupFlows([
            { id: 'essential', label: 'essential', value: Math.max(0, summary.essentialExpenses) },
            { id: 'nonessential', label: 'nonessential', value: Math.max(0, summary.nonessentialExpenses) },
            { id: 'cushion', label: 'cushion', value: cushion },
            { id: 'contributions', label: 'contributions', value: contributions },
            { id: 'remainder', label: 'remainder', value: remainder },
        ].filter((f) => f.value > 0)),
        withdrawals: Math.max(0, -summary.netContributions),
        // Resto negativo: el exceso salió del saldo previo, no de los
        // ingresos del periodo; sin esta fuente los destinos superan el 100 %.
        deficit: Math.max(0, -summary.remainder),
    };
}

/** Agrupa la cola pequeña en «Otros» para que el gráfico siga legible. */
export function groupFlows(flows: SankeyFlow[], maxVisible = 6): SankeyFlow[] {
    const merged = new Map<string, SankeyFlow>();
    for (const flow of flows) {
        const prev = merged.get(flow.id);
        if (prev) prev.value += flow.value;
        else merged.set(flow.id, { ...flow });
    }
    const sorted = [...merged.values()].filter((f) => f.value > 0).sort((a, b) => b.value - a.value);
    if (sorted.length <= maxVisible) return sorted;
    const head = sorted.slice(0, maxVisible - 1);
    const tail = sorted.slice(maxVisible - 1);
    const otherValue = tail.reduce((sum, f) => sum + f.value, 0);
    const existingOther = head.find((f) => f.id === 'other');
    if (existingOther) existingOther.value += otherValue;
    else head.push({ id: 'other', label: 'other', value: otherValue });
    return head.sort((a, b) => b.value - a.value);
}

export function normalizePersonalFinance(raw: unknown): PersonalFinanceData {
    const root = record(raw);
    const settings = normalizeSettings(root.settings);
    const summary = normalizeSummary(root.summary, settings.currency);
    const { flows, withdrawals, deficit } = normalizeFlows(root.sankey, summary);
    return {
        settings,
        summary,
        monthly: normalizeMonthly(root.monthly),
        flows,
        withdrawalsFlow: withdrawals,
        deficitFlow: deficit,
        entries: normalizeEntries(root.entries),
    };
}

/* ------------------------------------------------------------------ */
/* Ventanas de tiempo                                                  */
/* ------------------------------------------------------------------ */

export type PersonalFinanceWindow = '1m' | '3m' | '6m' | '12m' | 'ytd' | 'custom';

function isoDate(date: Date): string {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const d = String(date.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
}

/** Rango [from, to] de una ventana preset, anclado a meses naturales. */
export function windowRange(
    window: Exclude<PersonalFinanceWindow, 'custom'>,
    today: Date = new Date(),
): { from: string; to: string } {
    const to = isoDate(today);
    if (window === 'ytd') return { from: `${today.getFullYear()}-01-01`, to };
    const months = window === '1m' ? 1 : window === '3m' ? 3 : window === '6m' ? 6 : 12;
    const from = new Date(today.getFullYear(), today.getMonth() - (months - 1), 1);
    return { from: isoDate(from), to };
}

export function isValidDateString(value: string): boolean {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const date = new Date(`${value}T00:00:00Z`);
    return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/* ------------------------------------------------------------------ */
/* Validación de formularios (cliente y servidor comparten reglas)     */
/* ------------------------------------------------------------------ */

export interface SettingsInput {
    cashOutsideBroker: number;
    essentialMonthlyExpenses: number;
    cushionMonths: number;
    balanceAsOf: string;
    pendingReviewed?: boolean;
    currency: string;
}

export interface EntryInput {
    kind: PersonalFinanceEntryKind;
    category: string;
    essential: boolean;
    pending?: boolean;
    date: string;
    amount: number;
    currency?: string;
    note: string;
}

/** Campo de ajustes que no valida; el formulario lo traduce a su clave i18n. */
export type SettingsFieldError = 'cash' | 'essential' | 'cushion' | 'date' | 'currency';

export function validateSettings(input: SettingsInput): SettingsFieldError | null {
    if (!Number.isFinite(input.cashOutsideBroker) || input.cashOutsideBroker < 0) return 'cash';
    if (!Number.isFinite(input.essentialMonthlyExpenses) || input.essentialMonthlyExpenses < 0) return 'essential';
    if (!Number.isInteger(input.cushionMonths) || input.cushionMonths < 0 || input.cushionMonths > 24) return 'cushion';
    if (!isValidDateString(input.balanceAsOf)) return 'date';
    if (!/^[A-Z]{3}$/.test(input.currency)) return 'currency';
    return null;
}

/** Campo del movimiento que no valida; el formulario lo traduce a su clave i18n. */
export type EntryFieldError = 'kind' | 'category' | 'date' | 'amount';

export function validateEntry(input: EntryInput): EntryFieldError | null {
    if (input.kind !== 'income' && input.kind !== 'expense') return 'kind';
    if (input.pending && input.kind !== 'expense') return 'kind';
    if (!input.category.trim()) return 'category';
    if (!isValidDateString(input.date)) return 'date';
    if (!Number.isFinite(input.amount) || input.amount <= 0) return 'amount';
    return null;
}

/** Payload de PUT settings; la confirmación solo viaja si se indicó. */
export function settingsPayload(input: SettingsInput): Record<string, unknown> {
    return {
        outside_broker_balance: input.cashOutsideBroker,
        currency: input.currency,
        balance_date: input.balanceAsOf,
        essential_monthly: input.essentialMonthlyExpenses,
        cushion_months: input.cushionMonths,
        ...(input.pendingReviewed === undefined ? {} : { pending_reviewed: input.pendingReviewed }),
    };
}

export function entryPayload(input: EntryInput): Record<string, unknown> {
    return {
        kind: input.kind,
        category: input.category.trim().slice(0, 80),
        essential: input.kind === 'expense' ? input.essential : false,
        ...(input.pending === undefined ? {} : { pending: input.pending }),
        date: input.date,
        amount: input.amount,
        ...(input.currency ? { currency: input.currency.toUpperCase() } : {}),
        note: input.note.trim().slice(0, 500),
    };
}

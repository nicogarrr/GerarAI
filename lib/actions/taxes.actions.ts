'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { assertYear } from '@/lib/validation/pathParams';

export type TaxRecord = Record<string, unknown>;

/** GET /api/taxes/holdings — posiciones con base de coste para impuestos */
export async function getTaxHoldings(): Promise<TaxRecord[]> {
    await requireAuthenticatedUser();
    return researchRequest<TaxRecord[]>('/api/taxes/holdings');
}

/** GET /api/taxes/harvest/{fiscal_year} — escaneo de cosecha fiscal (solo lectura).
 *  Fuera de noviembre-diciembre solo calcula con force=true (bajo demanda). */
export async function getTaxHarvest(fiscalYear: number, force = false): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    const suffix = force ? '?force=true' : '';
    return researchRequest<TaxRecord>(`/api/taxes/harvest/${assertYear(fiscalYear, 'fiscalYear')}${suffix}`);
}

/** GET /api/taxes/report/{fiscal_year} — reporte fiscal anual */
export async function getTaxReport(fiscalYear: number): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    return researchRequest<TaxRecord>(`/api/taxes/report/${assertYear(fiscalYear, 'fiscalYear')}`);
}

/** POST /api/taxes/report/{fiscal_year}/regenerate — regenera el reporte fiscal */
export async function regenerateTaxReport(fiscalYear: number): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    return researchRequest<TaxRecord>(`/api/taxes/report/${assertYear(fiscalYear, 'fiscalYear')}/regenerate`, {
        method: 'POST',
    });
}

export type TaxAdvisorPack = {
    available: boolean;
    fiscal_year: number;
    filename: string;
    encoding: string;
    media_type: string;
    content: string;
    casillas_verified: boolean;
    casillas_basis: string | null;
    disclaimer: string;
};

/** GET /api/taxes/report/{fiscal_year}/advisor-pack — descarga pack CSV para asesoría */
export async function getTaxAdvisorPack(fiscalYear: number): Promise<TaxAdvisorPack> {
    await requireAuthenticatedUser();
    return researchRequest<TaxAdvisorPack>(
        `/api/taxes/report/${assertYear(fiscalYear, 'fiscalYear')}/advisor-pack`,
        { cache: 'no-store' },
    );
}

/** GET /api/taxes/modelo720/{fiscal_year}/thresholds — umbrales 720 por categoría (tri-estado) */
export async function getModelo720Thresholds(fiscalYear: number): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    return researchRequest<TaxRecord>(`/api/taxes/modelo720/${assertYear(fiscalYear, 'fiscalYear')}/thresholds`);
}

/** GET /api/taxes/modelo720/{fiscal_year}/file — fichero 720 (ayuda de cómputo) */
export async function getModelo720File(fiscalYear: number): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    return researchRequest<TaxRecord>(`/api/taxes/modelo720/${assertYear(fiscalYear, 'fiscalYear')}/file`);
}

/** Vista previa del Modelo 100 con TME manual, sin guardar datos fiscales. */
export async function previewTaxFiling(fiscalYear: number, tmePercent: number): Promise<TaxRecord> {
    await requireAuthenticatedUser();
    if (!Number.isFinite(tmePercent) || tmePercent < 0 || tmePercent > 100) {
        throw new Error('El tipo medio efectivo debe estar entre 0 y 100 %.');
    }
    return researchRequest<TaxRecord>(`/api/taxes/report/${assertYear(fiscalYear, 'fiscalYear')}/preview`, {
        method: 'POST',
        body: JSON.stringify({ tme_percent: tmePercent }),
    });
}

export type TaxCustodyEntity = {
    name: string;
    nif: string;
    street: string;
    city: string;
    zip: string;
    country: string;
    complement: string;
    region: string;
};

export type TaxDeclarant = {
    nif: string;
    apellidos_nombre: string;
    numero_declaracion: string;
    telefono: string;
    filed_720_before: boolean | null;
    custody: Record<string, string>;
    custody_entities: Record<string, TaxCustodyEntity>;
    first_acquisition_dates: Record<string, string>;
    partidas: string[];
};

export type TaxDeclarantInput = Partial<
    Omit<TaxDeclarant, 'partidas' | 'custody' | 'custody_entities' | 'first_acquisition_dates'>
> & {
    custody?: Record<string, string | null>;
    custody_entities?: Record<string, Partial<TaxCustodyEntity> | null>;
    first_acquisition_dates?: Record<string, string | null>;
};

/** GET /api/taxes/declarant — datos del declarante y partidas a las que asignar custodia */
export async function getTaxDeclarant(): Promise<TaxDeclarant> {
    await requireAuthenticatedUser();
    return researchRequest<TaxDeclarant>('/api/taxes/declarant', { cache: 'no-store' });
}

/** PUT /api/taxes/declarant — guarda los datos que lee el Modelo 720 */
export async function saveTaxDeclarant(input: TaxDeclarantInput): Promise<TaxDeclarant> {
    await requireAuthenticatedUser();
    return researchRequest<TaxDeclarant>('/api/taxes/declarant', {
        method: 'PUT',
        body: JSON.stringify(input),
    });
}

export type TaxAssistantStep = {
    id: string;
    status: 'ok' | 'atencion' | 'bloqueado' | 'desconocido' | 'pendiente';
    code?: string;
    detail: string;
    count?: number;
    categories?: string[];
};

export type TaxAssistantQueueItem = {
    source: string;
    kind: string;
    reason: string;
    ticker?: string | null;
    country?: string;
    date?: string;
    currency?: string;
};

export type TaxAssistantGuide720 = {
    status: TaxAssistantStep['status'];
    threshold_eur: number;
    categories?: string[];
    filing_window?: { from: string; to: string };
    points?: string[];
    modelo_721?: { evaluated: boolean; applies: boolean | null };
    sources?: string[];
};

export type TaxCalendarMilestone = {
    id: string;
    starts_on: string | null;
    ends_on: string | null;
    status: 'pasado' | 'en_curso' | 'proximo' | 'sin_fecha_oficial';
    official: boolean;
    days_to_start: number | null;
    days_to_end: number | null;
    sell_by?: string;
    domiciliacion_hasta?: string;
    segundo_plazo?: string;
};

export type TaxCalendar = {
    fiscal_year: number;
    as_of: string;
    milestones: TaxCalendarMilestone[];
    checklist: { code: string; milestone: string; status: string }[];
    alerts: string[];
    disclaimer: string;
};

export type TaxAssistant = {
    fiscal_year: number;
    overall: TaxAssistantStep['status'];
    steps: TaxAssistantStep[];
    review_queue?: TaxAssistantQueueItem[];
    guide_720?: TaxAssistantGuide720 | null;
    calendar?: TaxCalendar | null;
    disclaimer: string;
};

/** GET /api/taxes/assistant/{fiscal_year} — pasos de la renta (solo lectura) */
export async function getTaxAssistant(fiscalYear: number): Promise<TaxAssistant> {
    await requireAuthenticatedUser();
    return researchRequest<TaxAssistant>(`/api/taxes/assistant/${assertYear(fiscalYear, 'fiscalYear')}`, {
        cache: 'no-store',
    });
}

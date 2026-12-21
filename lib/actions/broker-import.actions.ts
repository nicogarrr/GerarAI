'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { requestCache } from '@/lib/cache/requestCache';
import {
    BROKER_MAX_BYTES,
    chunkBrokerItems,
    sortBrokerItems,
    type BrokerCommitResult,
    type BrokerPreview,
    type BrokerPreviewItem,
} from '@/lib/portfolio/broker-import';
import { jsonBody, researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

type BrokerCommitResponse = components['schemas']['PortfolioImportCommitOut'];

/**
 * Vista previa de un extracto de bróker: el backend detecta el formato por
 * cabeceras (Trade Republic, DEGIRO, MyInvestor/Inversis, XTB, IBKR
 * Activity) y devuelve patas, errores y avisos sin guardar nada.
 */
export async function previewBrokerImport(formData: FormData): Promise<BrokerPreview> {
    await requireAuthenticatedUser();
    const file = formData.get('file');
    if (!(file instanceof File) || file.size === 0) {
        throw new Error('Selecciona un extracto no vacío');
    }
    // Mismo límite que la UI (BROKER_MAX_BYTES): sin esto, un fichero entre
    // 3,5 y 4 MB llegaba al backend y uno mayor moría en el bodySizeLimit
    // de la action con un error que no dice el máximo.
    if (file.size > BROKER_MAX_BYTES) {
        throw new Error('El fichero supera los 3,5 MB. Exporta un periodo más corto o divídelo en varios ficheros.');
    }
    return researchRequest<BrokerPreview>('/api/portfolio/import/file', {
        method: 'POST',
        body: formData,
    });
}

/**
 * Confirma las patas de la vista previa en UN lote atómico (el commit
 * admite las 20.000 de la vista previa; trocear dejaba operaciones dentro
 * si un lote posterior fallaba). Reimportar no duplica: el backend
 * omite las patas ya registradas y las cuenta en duplicates_skipped.
 */
export async function commitBrokerImport(
    items: BrokerPreviewItem[],
    sourceFilename: string,
): Promise<BrokerCommitResult> {
    const user = await requireAuthenticatedUser();
    if (items.length === 0) throw new Error('No hay operaciones para importar');
    let imported = 0;
    let duplicates = 0;
    const chunks = chunkBrokerItems(sortBrokerItems(items));
    for (let i = 0; i < chunks.length; i += 1) {
        try {
            const result = await researchRequest<BrokerCommitResponse>('/api/portfolio/import/commit', {
                method: 'POST',
                body: jsonBody({ transactions: chunks[i], source_filename: sourceFilename }),
            });
            // Una respuesta incompleta no confirma el lote. Al sumar, null
            // se convertiría en cero y un campo ausente en NaN.
            if (
                result?.success !== true
                || !Number.isSafeInteger(result.imported_count) || result.imported_count < 0
                || !Number.isSafeInteger(result.duplicates_skipped) || result.duplicates_skipped < 0
                || result.imported_count + result.duplicates_skipped !== chunks[i].length
            ) {
                throw new Error('No se pudo confirmar el resultado del lote. Revisa las operaciones antes de reintentar.');
            }
            imported += result.imported_count;
            duplicates += result.duplicates_skipped;
        } catch (error) {
            // Atomicidad honesta: cada lote es atómico en el backend, pero el
            // extracto entero (>20.000 patas) no. Si un lote falla, los
            // anteriores ya están dentro: se devuelve el parcial con cifras
            // en vez de un error genérico que finge que no entró nada.
            // Reintentar es seguro: lo ya registrado se omite como duplicado.
            if (i === 0) throw error;
            const failedLegs = chunks.slice(i).reduce((n, c) => n + c.length, 0);
            for (const suffix of ['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends', 'quality']) {
                requestCache.invalidate(`portfolio:${user.id}:${suffix}`);
            }
            revalidatePath('/portfolio');
            revalidatePath('/inicio');
            return {
                success: false,
                partial: true,
                imported_count: imported,
                duplicates_skipped: duplicates,
                failed_legs: failedLegs,
                message: error instanceof Error ? error.message : '',
            };
        }
    }
    for (const suffix of ['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends', 'quality']) {
        requestCache.invalidate(`portfolio:${user.id}:${suffix}`);
    }
    revalidatePath('/portfolio');
    revalidatePath('/inicio');
    return {
        success: true,
        imported_count: imported,
        duplicates_skipped: duplicates,
        message: '',
    };
}

/**
 * Vista previa de un documento portable de actividades
 * (gerarai.activities v1, el que descarga «Exportar actividades»): el
 * backend valida esquema/versión y marca duplicados sin guardar nada.
 * La confirmación reutiliza commitBrokerImport con preview_items.
 */
export async function previewPortableImport(formData: FormData): Promise<BrokerPreview> {
    await requireAuthenticatedUser();
    const file = formData.get('file');
    if (!(file instanceof File) || file.size === 0) {
        throw new Error('Selecciona un documento no vacío');
    }
    if (file.size > BROKER_MAX_BYTES) {
        throw new Error('El fichero supera los 3,5 MB. Exporta un periodo más corto o divídelo en varios ficheros.');
    }
    let document: unknown;
    try {
        document = JSON.parse(await file.text());
    } catch {
        throw new Error('El fichero no es JSON válido');
    }
    return researchRequest<BrokerPreview>('/api/portfolio/activities/import/preview', {
        method: 'POST',
        body: jsonBody({ document }),
    });
}

/** Libro de operaciones portable (gerarai.activities v1) para descargar. */
export async function exportActivities(): Promise<Record<string, unknown>> {
    await requireAuthenticatedUser();
    return researchRequest<Record<string, unknown>>('/api/portfolio/activities/export');
}

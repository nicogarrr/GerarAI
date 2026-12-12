'use server';

import { revalidatePath } from 'next/cache';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { requestCache } from '@/lib/cache/requestCache';
import {
    chunkBrokerItems,
    sortBrokerItems,
    type BrokerCommitResult,
    type BrokerPreview,
    type BrokerPreviewItem,
} from '@/lib/portfolio/broker-import';
import { jsonBody, researchRequest } from '@/lib/research/client';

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
    return researchRequest<BrokerPreview>('/api/portfolio/import/file', {
        method: 'POST',
        body: formData,
    });
}

/**
 * Confirma las patas de la vista previa en lotes de 2.000 (tope del commit;
 * la vista previa admite 20.000 filas). Reimportar no duplica: el backend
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
    for (const chunk of chunkBrokerItems(sortBrokerItems(items))) {
        const result = await researchRequest<BrokerCommitResult>('/api/portfolio/import/commit', {
            method: 'POST',
            body: jsonBody({ transactions: chunk, source_filename: sourceFilename }),
        });
        imported += result.imported_count;
        duplicates += result.duplicates_skipped;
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

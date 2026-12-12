'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AppError, getFriendlyErrorMessage } from '@/lib/types/errors';
import { normalizeCapturePreview, type CaptureActionResult, type CaptureErrorKind } from '@/lib/portfolio/capture-import';
import { backendMessageForRequest, requestLocale } from '@/lib/research/backend-error-locale';

/**
 * Vista previa de importación por captura con LLM (BYOK). Ruta del backend
 * (#8350): POST /api/portfolio/image/vision-preview con JSON
 * {image_base64, allow_unknown_vision} y sin `keep_image` (la imagen no se
 * conserva). allow_unknown_vision=true porque el usuario eligió el modo IA
 * tras la declaración BYOK (proveedor/modelo y aviso de visión no
 * verificada en el panel): la allowlist de modelos verificados está vacía.
 * La respuesta se normaliza en `lib/portfolio/capture-import.ts`; el commit
 * reusa review+confirm de la
 * importación por imagen existente. Como en las demás server actions, los
 * motivos del backend se devuelven como dato: Next oculta los errores
 * lanzados en producción.
 */
function classify(status: number, message: string): CaptureErrorKind {
    if (status === 429) return 'rate_limit';
    if (/clave|api[\s_-]?key|byok|proveedor.*ia|sin.*modelo/i.test(message)) return 'no_byok';
    if (/ilegible|no se (pudo|reconoc)|sin posiciones|recorte/i.test(message)) return 'unreadable';
    return 'generic';
}

export async function previewCaptureImage(formData: FormData): Promise<CaptureActionResult> {
    await requireAuthenticatedUser();
    const file = formData.get('image');
    if (!(file instanceof File) || file.size === 0) {
        return { ok: false, kind: 'unreadable', error: 'No se recibió ninguna imagen' };
    }
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
        return { ok: false, kind: 'generic', error: 'Usa una imagen PNG, JPEG o WebP' };
    }
    if (file.size > 2 * 1024 * 1024) {
        return { ok: false, kind: 'generic', error: 'La imagen debe ocupar como máximo 2 MB' };
    }
    const body = {
        image_base64: Buffer.from(await file.arrayBuffer()).toString('base64'),
        allow_unknown_vision: true,
    };
    try {
        const data = await researchRequest<unknown>('/api/portfolio/image/vision-preview', {
            method: 'POST',
            body: JSON.stringify(body),
            timeoutMs: 55_000,
            retryOnRateLimit: false,
            retryOnTimeout: false,
        });
        return { ok: true, data: normalizeCapturePreview(data) };
    } catch (error) {
        const digest = (error as { digest?: unknown })?.digest;
        if (typeof digest === 'string' && digest.startsWith('NEXT_')) throw error;
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR') {
            const cause = error.cause as { retryAfterSeconds?: unknown } | null;
            return {
                ok: false,
                kind: classify(error.statusCode, error.message),
                error: await backendMessageForRequest(error.message),
                retryAfterSeconds: typeof cause?.retryAfterSeconds === 'number' ? cause.retryAfterSeconds : null,
            };
        }
        return { ok: false, kind: 'generic', error: getFriendlyErrorMessage(error, { locale: await requestLocale() }) };
    }
}

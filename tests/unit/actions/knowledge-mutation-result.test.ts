import { describe, expect, it, vi } from 'vitest';

// La capa de identidad pide sesion de Next (no existe en vitest); se mockea
// para que el test del motor caido llegue al fetch stubeado.
vi.mock('@/lib/auth/research-identity', () => ({
    normalizeResearchBody: async (body: unknown) => ({ body, contentType: null }),
    researchIdentityHeaders: async () => ({}),
}));

import {
    createKnowledgeCollectionResult,
    reviseKnowledgePrincipleResult,
    setKnowledgeDocumentVisibilityResult,
    uploadKnowledgeDocumentResult,
} from '@/lib/actions/research-tools.actions';

// Carril B (30-oct-2026): una validacion de formulario de la Biblioteca
// lanzada desde la server action llegaba a produccion enmascarada por Next
// (mensaje generico + digest) y MutationForm la clasificaba como motor
// caido («El motor de analisis no responde…») cuando el problema era el
// formulario. Ahora vuelve como resultado tipado con su mensaje en español.
describe('knowledge mutation results', () => {
    it('subir sin documento devuelve validacion con mensaje, no un throw', async () => {
        const formData = new FormData();
        await expect(uploadKnowledgeDocumentResult(formData)).resolves.toEqual({
            ok: false,
            cause: 'validation',
            message: 'Elige un documento para subir.',
        });
    });

    it('un documento vacio (0 bytes) tambien es validacion', async () => {
        const formData = new FormData();
        formData.set('file', new File([], 'vacio.pdf'));
        await expect(uploadKnowledgeDocumentResult(formData)).resolves.toEqual({
            ok: false,
            cause: 'validation',
            message: 'Elige un documento para subir.',
        });
    });

    it('crear coleccion sin nombre devuelve el mensaje del campo', async () => {
        const formData = new FormData();
        formData.set('name', '   ');
        await expect(createKnowledgeCollectionResult(formData)).resolves.toEqual({
            ok: false,
            cause: 'validation',
            message: 'Ponle un nombre a la colección.',
        });
    });

    it('revisar principio sin texto devuelve el mensaje del campo', async () => {
        const formData = new FormData();
        formData.set('principle', '');
        formData.set('category', 'Valuación');
        await expect(reviseKnowledgePrincipleResult(1, formData)).resolves.toEqual({
            ok: false,
            cause: 'validation',
            message: 'El principio no puede quedar vacío.',
        });
    });

    it('un fallo que no es de validacion (motor caido) sigue lanzando', async () => {
        // Documento valido: la action pasa la validacion y llama al motor;
        // si ese fetch falla, el error NO se traga (el cliente ofrece
        // reintentar). Se stubea fetch para no depender de red.
        const original = globalThis.fetch;
        globalThis.fetch = (() => Promise.reject(new Error('fetch failed'))) as typeof fetch;
        try {
            const formData = new FormData();
            formData.set('file', new File(['contenido'], 'tesis.md', { type: 'text/markdown' }));
            await expect(uploadKnowledgeDocumentResult(formData)).rejects.toThrow();
        } finally {
            globalThis.fetch = original;
        }
    });
});


describe('CT-02: el motivo exacto del precio llega como resultado tipado', () => {
    // El formulario real de subida usa uploadKnowledgeDocumentResult y el
    // de visibilidad setKnowledgeDocumentVisibilityResult: ninguno puede
    // depender de que Next preserve el detalle de un throw en producción.
    const uploadForm = (price: string) => {
        const f = new FormData();
        f.set('file', new File(['tesis'], 'tesis.md', { type: 'text/markdown' }));
        f.set('visibility', 'community');
        f.set('share_confirm', '1');
        f.set('price_eur', price);
        return f;
    };

    it('subida con «1,000» devuelve el motivo del parser, no el rango genérico', async () => {
        const result = await uploadKnowledgeDocumentResult(uploadForm('1,000'));
        expect(result).toEqual({
            ok: false, cause: 'validation',
            message: 'El precio admite como máximo dos decimales, por ejemplo 9,50.',
        });
    });

    it('cambio de visibilidad con «2.000» devuelve el motivo del parser', async () => {
        const f = new FormData();
        f.set('visibility', 'community');
        f.set('share_confirm', '1');
        f.set('price_eur', '2.000');
        const result = await setKnowledgeDocumentVisibilityResult(7, f);
        expect(result).toEqual({
            ok: false, cause: 'validation',
            message: 'El precio supera el máximo permitido por ahora (1.000 €).',
        });
    });

    it('la confirmación de compartir sigue con su mensaje mapeado', async () => {
        const f = new FormData();
        f.set('visibility', 'community');
        f.set('price_eur', '9,5');
        const result = await setKnowledgeDocumentVisibilityResult(7, f);
        expect(result).toEqual({
            ok: false, cause: 'validation',
            message: 'Confirma que quieres compartirla con la comunidad.',
        });
    });
});

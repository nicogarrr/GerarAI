'use client';

import { useState } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { deleteSotpResult } from '@/lib/actions/sotp.actions';
import { useLocale, useT } from '@/lib/i18n/client';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage, isNextRedirectError } from '@/lib/types/errors';

/**
 * Borrado del desglose SOTP con el mismo contrato que el resto de borrados
 * del repo (DeleteKnowledgeButton): el botón visible solo abre el diálogo y
 * la mutación no corre hasta que se confirma. Sin <form> de transporte con
 * el submit oculto: el flujo completo (botón -> diálogo -> confirmar) es
 * operable por teclado y por lector de pantalla, y el error queda en línea
 * con role="alert" como en MutationForm.
 */
export function DeleteSotpResultButton({ ticker }: { ticker: string }) {
    const t = useT();
    const locale = useLocale();
    const [confirmOpen, setConfirmOpen] = useState(false);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const handleDelete = async () => {
        if (pending) return;
        setError(null);
        setPending(true);
        try {
            const result = await deleteSotpResult(ticker);
            // Contrato de resultado tipado (como MutationForm): un
            // { ok: false } es un rechazo de negocio con su mensaje, va al
            // error en línea y NUNCA al toast de éxito.
            if (result && result.ok === false) {
                setError(result.message.trim() ? result.message : t('errors.mutationFailed'));
                return;
            }
            toast.success(t('research.sotp.deleted'));
        } catch (err) {
            // Los redirects de Next forman parte de la navegación: re-lanzarlos.
            if (isNextRedirectError(err)) throw err;
            // Error en línea siempre visible: ningún borrado falla en silencio.
            setError(getFriendlyErrorMessage(err, { locale }));
            // Toast SOLO cuando aporta una acción (B7), como MutationForm.
            const cause = classifyError(err);
            if (cause === 'offline' || cause === 'rate_limited' || cause === 'stale' || cause === 'duplicate') {
                showErrorToast(err, {
                    onRetry: handleDelete,
                    successMessage: t('research.sotp.deleted'),
                });
            }
        } finally {
            setPending(false);
        }
    };

    return (
        <>
            <Button
                aria-busy={pending}
                className="mt-3 w-fit"
                disabled={pending}
                onClick={() => setConfirmOpen(true)}
                type="button"
                variant="outline"
            >
                {t('research.sotp.delete')}
            </Button>
            {pending ? (
                <span aria-live="polite" role="status" className="sr-only">
                    {t('auth.fields.submitting')}
                </span>
            ) : null}
            {error ? (
                <p className="mt-3 text-sm text-red-300" role="alert">
                    {error}
                </p>
            ) : null}
            <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title={t('research.sotp.deleteConfirmTitle')}
                description={t('research.sotp.deleteConfirmDescription')}
                onConfirm={handleDelete}
            />
        </>
    );
}

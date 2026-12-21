'use client';

import { startTransition, useEffect, useRef, useState, type ComponentPropsWithoutRef } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage, isNextRedirectError } from '@/lib/types/errors';
import { useLocale, useT } from '@/lib/i18n/client';

type MutationFormProps = Omit<ComponentPropsWithoutRef<'form'>, 'action'> & {
  action: (formData: FormData) => Promise<unknown>;
  successMessage?: string;
  resetOnSuccess?: boolean;
  preserveInputsOnError?: boolean;
  showSuccessInline?: boolean;
};

export function MutationForm({
  action,
  children,
  successMessage,
  resetOnSuccess = false,
  preserveInputsOnError = false,
  showSuccessInline = false,
  onChangeCapture,
  onResetCapture,
  onSubmit,
  ...props
}: MutationFormProps) {
  const t = useT();
  const locale = useLocale();
  const resolvedSuccessMessage = successMessage ?? t('auth.fields.defaultSuccess');
  const formRef = useRef<HTMLFormElement>(null);
  const lastAttempt = useRef<symbol | null>(null);
  const draftRevision = useRef(0);
  const submissionInFlight = useRef(false);
  const [success, setSuccess] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isPending, setIsPending] = useState(false);

  useEffect(() => () => { lastAttempt.current = null; }, []);

  async function submit(formData: FormData) {
    if (isPending || (preserveInputsOnError && submissionInFlight.current)) return;
    // On the opt-in path a second submit can arrive before React commits
    // the pending render. Claim the operation synchronously, including retries.
    if (preserveInputsOnError) submissionInFlight.current = true;
    const attempt = Symbol();
    const submittedRevision = draftRevision.current;
    lastAttempt.current = attempt;
    setError(null);
    setSuccess(null);
    setIsPending(true);
    try {
      const result = await action(formData);
      // Contrato de resultado tipado (carril B, p.ej. createAlertResult /
      // uploadKnowledgeDocumentResult): un { ok: false } es un rechazo de
      // negocio con su mensaje, no un exito: va al error inline y NUNCA al
      // toast de exito. Sin este caso MutationForm celebraba el rechazo.
      if (result && typeof result === 'object' && 'ok' in result && (result as { ok: unknown }).ok === false) {
        const message =
          'message' in result && typeof (result as { message: unknown }).message === 'string'
            ? (result as { message: string }).message
            : t('errors.mutationFailed');
        setError(message);
        return;
      }
      const message = result && typeof result === 'object' && 'message' in result && typeof result.message === 'string' ? result.message : resolvedSuccessMessage;
      if (resetOnSuccess) formRef.current?.reset();
      toast.success(message);
      if (showSuccessInline) setSuccess(message);
    } catch (err) {
      // Los redirects de Next forman parte de la navegación: re-lanzarlos.
      if (isNextRedirectError(err)) throw err;
      // Error inline siempre visible: ningún submit falla en silencio.
      setError(getFriendlyErrorMessage(err, { locale }));
      // Toast SOLO cuando aporta una acción (B7): motor caído -> "Reintentar"
      // con los mismos datos; versión obsoleta -> "Recargar"; duplicado ->
      // aviso informativo. Para el resto de causas el toast repetía el
      // mensaje inline sin añadir nada.
      const cause = classifyError(err);
      if (cause === 'offline' || cause === 'rate_limited' || cause === 'stale' || cause === 'duplicate') {
        // submit validates the result and owns the success toast.
        showErrorToast(err, {
          onRetry: async () => {
            // A retry can replay only its own unedited draft.
            if (lastAttempt.current !== attempt) return;
            if (preserveInputsOnError && draftRevision.current !== submittedRevision) {
              setError(t('auth.fields.retryEditedDraft'));
              return;
            }
            await submit(formData);
          },
        });
      }
    } finally {
      if (preserveInputsOnError) submissionInFlight.current = false;
      setIsPending(false);
    }
  }

  function submitPreservingInputs(event: Parameters<NonNullable<MutationFormProps['onSubmit']>>[0]) {
    onSubmit?.(event);
    if (event.defaultPrevented) return;
    event.preventDefault();
    // React form actions reset native fields when the promise resolves,
    // including a business rejection handled inline. Draft-sensitive forms
    // use the same action via the submit event and reset only on success.
    const submitter = (event.nativeEvent as SubmitEvent).submitter;
    const data = new FormData(event.currentTarget, submitter);
    startTransition(() => submit(data));
  }

  return (
    <form {...props} action={submit}
      onChangeCapture={preserveInputsOnError ? (event) => {
        draftRevision.current += 1;
        onChangeCapture?.(event);
      } : onChangeCapture}
      onResetCapture={preserveInputsOnError ? (event) => {
        draftRevision.current += 1;
        onResetCapture?.(event);
      } : onResetCapture}
      onSubmit={preserveInputsOnError ? submitPreservingInputs : onSubmit} aria-busy={isPending} ref={formRef}>
      {isPending ? (
        <span aria-live="polite" role="status" className="sr-only">
          {t('auth.fields.submitting')}
        </span>
      ) : null}
      <fieldset disabled={isPending} className="contents">
        {children}
      </fieldset>
      {success ? <p className="mt-3 text-sm text-teal-300" role="status">{success}</p> : null}
      {error ? (
        <p className="mt-3 text-sm text-red-300" role="alert">
          {error}
        </p>
      ) : null}
    </form>
  );
}

'use client';

import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { requestAccess } from '@/lib/actions/access-request.actions';
import { ACCESS_REQUEST_LIMITS } from '@/lib/access-request';
import { useT } from '@/lib/i18n/client';
import { useAuthPublicHref } from '@/components/auth/AuthNavigationLocale';

/**
 * Formulario "Pedir acceso" (registro cerrado). El campo `honeypot` va oculto a
 * las personas: si un bot lo rellena, el servidor responde bien y no guarda nada.
 */
const FIELD_IDS: Record<string, string> = { name: 'ar-name', email: 'ar-email', note: 'ar-note' };

type AccessRequestFormProps = {
    /** En /precios el visitante elige plan; el texto viaja dentro de la nota. */
    showPlanSelect?: boolean;
    defaultPlan?: 'free' | 'inversor' | 'pro';
};

export default function AccessRequestForm({ showPlanSelect = false, defaultPlan = 'inversor' }: AccessRequestFormProps) {
    const t = useT();
    const authHref = useAuthPublicHref();
    const [pending, setPending] = useState(false);
    const [done, setDone] = useState<string | null>(null);
    const [error, setError] = useState<{ message: string; field?: string } | null>(null);
    const [accepted, setAccepted] = useState(false);
    const confirmationRef = useRef<HTMLDivElement>(null);
    const focusConfirmation = useRef(false);
    useEffect(() => {
        if (done && focusConfirmation.current) confirmationRef.current?.focus();
    }, [done]);
    // Un error de campo lleva el foco al campo (el aviso queda enlazado con aria-describedby).
    useEffect(() => {
        const id = error?.field ? FIELD_IDS[error.field] : undefined;
        if (id) document.getElementById(id)?.focus();
    }, [error]);

    async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
        event.preventDefault();
        if (!accepted) {
            setError({ message: t('auth.accessRequest.termsRequired') });
            return;
        }
        const formElement = event.currentTarget;
        const form = new FormData(formElement);
        const note = String(form.get('note') ?? '');
        const plan = showPlanSelect ? String(form.get('plan') ?? defaultPlan) : null;
        const planLabel =
            plan === 'free'
                ? t('auth.accessRequest.planFree')
                : plan === 'pro'
                  ? t('auth.accessRequest.planPro')
                  : plan === 'inversor'
                    ? t('auth.accessRequest.planInversor')
                    : null;
        // El plan va delante: si la nota es larga, se recorta la nota, no el plan.
        const noteWithPlan = planLabel
            ? `${t('auth.accessRequest.planNote', { plan: planLabel })}${note.trim() ? `\n${note}` : ''}`.slice(
                  0,
                  ACCESS_REQUEST_LIMITS.noteMax,
              )
            : note;
        setPending(true);
        setError(null);
        try {
            const result = await requestAccess({
                name: form.get('name'),
                email: form.get('email'),
                note: noteWithPlan,
                honeypot: form.get('website'),
            });
            if (result.ok) {
                // El formulario desaparece al confirmar. Devuelve un destino al
                // foco, salvo si la persona ya se movió a otro control visible.
                const active = document.activeElement;
                focusConfirmation.current = !active || active === document.body || formElement.contains(active);
                setDone(result.message);
            } else {
                setError({ message: result.message, field: result.field });
            }
        } catch {
            setError({ message: t('auth.accessRequest.sendError') });
        } finally {
            setPending(false);
        }
    }

    if (done) {
        return (
            <div ref={confirmationRef} role="status" tabIndex={-1} className="rounded-lg border border-teal-900/60 bg-teal-950/20 p-4 text-sm leading-6 text-teal-100">
                {done}
            </div>
        );
    }

    return (
        <form onSubmit={onSubmit} className="space-y-5" aria-label={t('auth.accessRequest.ariaLabel')} noValidate>
            <div>
                <label htmlFor="ar-name" className="form-label mb-2 block">{t('auth.accessRequest.nameLabel')}</label>
                <input id="ar-name" name="name" required maxLength={ACCESS_REQUEST_LIMITS.nameMax} autoComplete="name" className="form-input block w-full" aria-invalid={error?.field === 'name'} aria-describedby={error?.field === 'name' ? 'ar-error' : undefined} />
            </div>
            <div>
                <label htmlFor="ar-email" className="form-label mb-2 block">{t('auth.accessRequest.emailLabel')}</label>
                <input id="ar-email" name="email" type="email" required maxLength={ACCESS_REQUEST_LIMITS.emailMax} autoComplete="email" className="form-input block w-full" aria-invalid={error?.field === 'email'} aria-describedby={error?.field === 'email' ? 'ar-error' : undefined} />
            </div>
            {showPlanSelect ? (
                <div>
                    <label htmlFor="ar-plan" className="form-label mb-2 block">{t('auth.accessRequest.planLabel')}</label>
                    <select id="ar-plan" name="plan" defaultValue={defaultPlan} className="form-input block w-full">
                        <option value="free">{t('auth.accessRequest.planFree')}</option>
                        <option value="inversor">{t('auth.accessRequest.planInversor')}</option>
                        <option value="pro">{t('auth.accessRequest.planPro')}</option>
                    </select>
                </div>
            ) : null}
            <div>
                <label htmlFor="ar-note" className="form-label mb-2 block">{t('auth.accessRequest.noteLabel')}</label>
                <textarea id="ar-note" name="note" rows={5} maxLength={ACCESS_REQUEST_LIMITS.noteMax} placeholder={t('auth.accessRequest.notePlaceholder')} className="form-input block min-h-36 overflow-y-auto w-full resize-y" aria-invalid={error?.field === 'note'} aria-describedby={error?.field === 'note' ? 'ar-error' : undefined} />
            </div>
            {/* Campo trampa: fuera de pantalla y fuera del orden de tabulacion. */}
            <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
                <input id="ar-website" name="website" tabIndex={-1} autoComplete="off" aria-hidden="true" />
            </div>
            {error ? <p id="ar-error" role="alert" className="text-sm text-red-400">{error.message}</p> : null}
            <label className="flex min-h-11 cursor-pointer items-start gap-2.5 py-2 text-sm leading-5 text-gray-400" htmlFor="ar-accept-terms">
                <input
                    id="ar-accept-terms"
                    type="checkbox"
                    className="mt-0.5 size-4 shrink-0 accent-teal-500"
                    checked={accepted}
                    onChange={(event) => setAccepted(event.target.checked)}
                />
                <span>
                    {t('auth.signUp.acceptTermsPrefix')}{' '}
                    <a className="text-teal-300 underline underline-offset-4 hover:text-teal-200 inline-flex min-h-11 items-center" href={authHref('/terminos')} target="_blank" rel="noreferrer">
                        {t('auth.signUp.termsLink')}
                    </a>{' '}
                    {t('auth.signUp.acceptTermsMiddle')}{' '}
                    <a className="text-teal-300 underline underline-offset-4 hover:text-teal-200 inline-flex min-h-11 items-center" href={authHref('/privacidad')} target="_blank" rel="noreferrer">
                        {t('auth.signUp.privacyLink')}
                    </a>
                    {t('auth.signUp.acceptTermsSuffix')}
                </span>
            </label>
            <Button type="submit" size="lg" disabled={pending || !accepted} className="w-full">
                {pending ? t('auth.accessRequest.submitting') : t('auth.accessRequest.submit')}
            </Button>
        </form>
    );
}

'use client';

import {useForm, type FieldErrors} from "react-hook-form";
import {Button} from "@/components/ui/button";
import InputField from "@/components/forms/InputField";
import {useT} from "@/lib/i18n/client";
import { useAuthPublicHref } from '@/components/auth/AuthNavigationLocale';
import {CountrySelectField} from "@/components/forms/CountrySelectField";
import FooterLink from "@/components/forms/FooterLink";
import {signUpWithEmail} from "@/lib/actions/auth.actions";
import {emailFieldValidation} from "@/lib/validation/email";
import {validateUsernameForClaim} from "@/lib/auth/username-policy";
import AccessRequestForm from "@/components/forms/AccessRequestForm";
import AccountStatusNotice from "@/components/auth/AccountStatusNotice";
import {afterSignUpRoute, cuentaPendienteHref, type PendingAccountState} from "@/lib/auth/pending-account";
import {useRouter} from "next/navigation";
import SocialSignInButtons from "@/components/auth/SocialSignInButtons";
import type { OAuthProviderId } from "@/lib/auth/oauth-providers";
import { storeSignupIntent, type SignupIntent } from "@/lib/auth/signup-intent";
import React from "react";

/**
 * Formulario de alta. Recibe `signUpOpen` desde el servidor porque
 * `ALLOW_PUBLIC_SIGNUP` no es `NEXT_PUBLIC_*`: leerlo en el cliente daría
 * siempre `undefined` y el aviso de registro cerrado nunca aparecería.
 * `inviteOnly`: alta solo para los emails invitados (SIGNUP_ALLOWLIST).
 * `invitationsEnabled`: con el registro cerrado, enlaza al alta para invitados.
 */
/** `formToken`: firmado por el servidor al renderizar la pagina (anti-bots, lib/auth/signup-gate.ts). */
type SignUpFormProps = { signUpOpen: boolean; inviteOnly?: boolean; invitationsEnabled?: boolean; formToken?: string; oauthProviders?: readonly OAuthProviderId[]; intent?: SignupIntent | null };

const SignUpForm = ({ signUpOpen, inviteOnly = false, invitationsEnabled = false, formToken = '', oauthProviders = [], intent = null }: SignUpFormProps) => {
    const t = useT();
    const authHref = useAuthPublicHref();
    const router = useRouter()
    const [registeredState, setRegisteredState] = React.useState<PendingAccountState | null>(null);
    // Sin JS aún no hay onSubmit: un submit nativo haría GET con los campos en la
    // URL (contraseña incluida). El botón nace deshabilitado hasta hidratar y el
    // form declara method="post" como segunda barrera.
    const [hydrated, setHydrated] = React.useState(false);
    React.useEffect(() => { setHydrated(true); storeSignupIntent(intent); }, [intent]);
    const honeypotRef = React.useRef<HTMLInputElement>(null);
    // El fallo se queda en pantalla como alerta (un toast desaparece antes de poder leerlo) y recibe el foco.
    const [formError, setFormError] = React.useState<{ title: string; description: string } | null>(null);
    const errorRef = React.useRef<HTMLDivElement>(null);
    React.useEffect(() => { if (formError) errorRef.current?.focus(); }, [formError]);
    const {
        register,
        handleSubmit,
        control,
        formState: { errors, isSubmitting },
    } = useForm<SignUpFormData>({
        defaultValues: {
            fullName: '',
            username: '',
            email: '',
            password: '',
            country: 'ES',
            acceptTerms: false,
        },
        mode: 'onBlur',
        // Foco manual en onInvalid: RHF 7.92 movía el foco al checkbox de
        // términos (último campo) aunque hubiera campos de texto inválidos
        // antes (medido en prod 3-dic-2026, reproducido en jsdom).
        shouldFocusError: false,
    }, );

    // WCAG 3.3.1 / patrón WAI: el foco va al PRIMER campo inválido en el
    // orden del formulario. El combobox de país no tiene id propio: se
    // localiza por su clase de trigger.
    const FIELD_FOCUS_ORDER: ReadonlyArray<{ name: keyof SignUpFormData; selector: string }> = [
        { name: 'fullName', selector: '#fullName' },
        { name: 'username', selector: '#username' },
        { name: 'email', selector: '#email' },
        { name: 'password', selector: '#password' },
        // country no está: es inalcanzable como inválido (default 'ES',
        // required y la UI no permite vaciarlo), así que ningún test podría
        // matar un mutante en su selector.
        { name: 'acceptTerms', selector: '#acceptTerms' },
    ];
    const onInvalid = (formErrors: FieldErrors<SignUpFormData>) => {
        const first = FIELD_FOCUS_ORDER.find((field) => formErrors[field.name]);
        if (first) document.querySelector<HTMLElement>(first.selector)?.focus();
    };

    const onSubmit = async (data: SignUpFormData) => {
        setFormError(null);
        try {
            const result = await signUpWithEmail({
                ...data,
                ...(honeypotRef.current?.value ? { website: honeypotRef.current.value } : {}),
                ...(formToken ? { formToken } : {}),
            });
            if (result.success) {
                // Registro abierto con aprobacion: toda cuenta nueva nace
                // pendiente y sin sesion (autoSignIn=false), asi que /inicio
                // rebotaria a /sign-in. Solo un 'approved' explicito entra
                // directo; el resto ve la pantalla de cuenta pendiente.
                const route = afterSignUpRoute(result.accountStatus);
                if (route === '/inicio') {
                    // Intención previa: volver a donde iba y dejar la
                    // pregunta como borrador en el Cerebro (sin enviarla).
                    const destination = intent?.next ?? '/inicio';
                    // La pregunta la recoge el Cerebro al llegar (intent en localStorage).
                    router.push(destination);
                    return;
                }
                setRegisteredState(route);
                // La URL pasa a la de la pantalla de estado (sin navegar: ver
                // abajo). Antes se quedaba en /sign-up: al recargar, o al
                // volver a la pestaña al día siguiente, reaparecía el
                // formulario vacío y el usuario creía que el alta había
                // fallado (y repetirla daba «email ya registrado").
                window.history.replaceState(null, '', cuentaPendienteHref(route));
                return;
            }
            setFormError({ title: t('auth.signUp.failedTitle'), description: result.error ?? t('auth.signUp.failedFallback') });
        } catch (e) {
            setFormError({ title: t('auth.signUp.failedTitle'), description: e instanceof Error ? e.message : t('auth.signUp.unexpectedError') });
        }
    }

    // Alta completada: la pantalla de cuenta pendiente sustituye al
    // formulario (sin navegar: el layout de (auth) redirigiria a /inicio si
    // el despliegue aun crea sesion en el alta).
    if (registeredState) {
        return <AccountStatusNotice state={registeredState} />;
    }

    return (
        <>
            <h1 className="form-title !mb-2">{signUpOpen ? t('auth.signUp.titleOpen') : t('auth.signUp.titleClosed')}</h1>
            {/* Una sola nota por pantalla: abierto, la de aprobacion manual
                (plazo y estado, sin subtitulo que la repita); cerrado, el
                subtitulo corto y el detalle dentro del aviso destacado. */}
            {signUpOpen ? (
                <p className="mb-5 text-base leading-6 text-gray-400">{t('auth.signUp.approvalNote')}</p>
            ) : (
                <p className="mb-5 text-base leading-6 text-gray-400">{t('auth.signUp.subtitleClosed')}</p>
            )}

            {/* En producción el alta está cerrada por defecto (`disableSignUp`
                en `lib/better-auth/auth.ts`, que se abre con
                ALLOW_PUBLIC_SIGNUP=true). Se dice ANTES de rellenar el
                formulario en lugar de dejar que el usuario descubra el
                rechazo al enviarlo. */}
            {intent ? <p className="mb-5 -mt-2 text-base leading-6 text-teal-200" data-testid="signup-intent-note">{t('auth.signUp.intentNote')}</p> : null}
            {!signUpOpen ? (
                <div className="mb-5 rounded-lg border border-gray-700/60 bg-gray-800/20 p-4">
                    <p className="text-base font-semibold text-gray-200">{t('auth.signUp.closedTitle')}</p>
                    <p className="mt-1 text-base leading-6 text-gray-200/90">
                        {t('auth.signUp.closedBody')}{' '}
                        <a href={authHref('/sign-in')} className="underline underline-offset-4 hover:text-gray-200 inline-flex min-h-11 items-center">
                            {t('auth.signUp.closedSignIn')}
                        </a>
                        .
                    </p>
                    {invitationsEnabled ? (
                        <p className="mt-2 text-base leading-6 text-gray-200/90">
                            {t('auth.signUp.inviteBody')}{' '}
                            <a href={authHref('/sign-up?invitacion=1')} className="underline underline-offset-4 hover:text-gray-200 inline-flex min-h-11 items-center">
                                {t('auth.signUp.inviteLink')}
                            </a>
                            .
                        </p>
                    ) : null}
                </div>
            ) : null}

            {inviteOnly ? (
                <div className="mb-5 rounded-lg border border-teal-900/60 bg-teal-950/20 p-4">
                    <p className="text-base font-semibold text-teal-200">{t('auth.signUp.inviteOnlyTitle')}</p>
                    <p className="mt-1 text-base leading-6 text-teal-100/90">
                        {t('auth.signUp.inviteOnlyBody')}{' '}
                        <a href={authHref('/sign-up')} className="underline underline-offset-4 hover:text-teal-100 inline-flex min-h-11 items-center">
                            {t('auth.signUp.inviteOnlyLink')}
                        </a>
                        .
                    </p>
                </div>
            ) : null}

            {/* Registro cerrado: el formulario de alta se sustituye por la solicitud de acceso
                (el servidor rechazaria el alta de todos modos). */}
            {!signUpOpen ? <>
                <AccessRequestForm />
                <div className="mt-4"><FooterLink text={t('auth.signUp.haveAccount')} linkText={t('auth.signIn.submit')} href="/sign-in" /></div>
            </> : (<>
            <SocialSignInButtons providers={oauthProviders} callbackURL={intent?.next ?? "/inicio"} />
            <form method="post" onSubmit={(event) => { void handleSubmit(onSubmit, onInvalid)(event); }} className="space-y-4">
                {/* Campo trampa: fuera de pantalla y fuera del orden de tabulacion. */}
                <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
                    <input id="su-website" ref={honeypotRef} name="website" tabIndex={-1} autoComplete="off" aria-hidden="true" />
                </div>
                <InputField
                    name="fullName"
                    label={t('auth.signUp.fullNameLabel')}
                    placeholder={t('auth.signUp.fullNamePlaceholder')}
                    register={register}
                    error={errors.fullName}
                    validation={{ required: t('auth.signUp.fullNameRequired'), minLength: { value: 2, message: t('auth.signUp.fullNameMinLength') } }}
                />

                <div>
                    <InputField
                        name="username"
                        label={t('auth.signUp.usernameLabel')}
                        placeholder={t('auth.signUp.usernamePlaceholder')}
                        register={register}
                        error={errors.username}
                        autoComplete="username"
                        validation={{
                            required: t('auth.signUp.usernameRequired'),
                            validate: (value: string) => validateUsernameForClaim(value).ok || t('auth.signUp.usernameInvalid'),
                        }}
                    />
                    <p className="mt-1.5 text-base leading-6 text-gray-400">{t('auth.signUp.usernameHint')}</p>
                </div>

                <InputField
                    name="email"
                    autoComplete="email"
                    label={t('auth.signIn.emailLabel')}
                    placeholder={t('auth.signIn.emailPlaceholder')}
                    register={register}
                    error={errors.email}
                    validation={emailFieldValidation({
                        required: t('auth.fields.emailRequired'),
                        invalid: t('auth.fields.emailInvalid'),
                    })}
                />

                <InputField
                    name="password"
                    label={t('auth.signIn.passwordLabel')}
                    placeholder={t('auth.signUp.passwordPlaceholder')}
                    type="password"
                    autoComplete="new-password"
                    register={register}
                    error={errors.password}
                    hint={t('auth.signUp.passwordHint')}
                    validation={{ required: t('auth.signIn.passwordRequired'), minLength: { value: 8, message: t('auth.signIn.passwordMinLength') }, maxLength: { value: 128, message: t('auth.signUp.passwordMaxLength') } }}
                />

                <CountrySelectField
                    name="country"
                    label={t('auth.signUp.countryLabel')}
                    control={control}
                    error={errors.country}
                    required
                />

                {/* Consentimiento obligatorio: sin aceptar los documentos
                    legales no se crea la cuenta. Los enlaces abren en otra
                    pestaña para no perder lo ya rellenado. */}
                <div>
                    <label className="flex min-h-11 cursor-pointer items-start gap-2.5 py-2 text-sm leading-5 text-gray-400" htmlFor="acceptTerms">
                        <input
                            id="acceptTerms"
                            type="checkbox"
                            className="mt-0.5 size-4 shrink-0 accent-teal-500"
                            aria-invalid={!!errors.acceptTerms}
                            aria-describedby={errors.acceptTerms ? 'acceptTerms-error' : undefined}
                            {...register('acceptTerms', {
                                required: t('auth.signUp.acceptTermsRequired'),
                            })}
                        />
                        <span>
                            {t('auth.signUp.acceptTermsPrefix')}{' '}
                            {t('auth.signUp.termsLink')}{' '}
                            {t('auth.signUp.acceptTermsMiddle')}{' '}
                            {t('auth.signUp.privacyLink')}{t('auth.signUp.acceptTermsSuffix')}
                        </span>
                    </label>
                    <ul className="grid gap-2 min-[480px]:grid-cols-2">
                        <li>
                            <a
                                className="flex min-h-11 items-center rounded-lg border border-input px-3 py-2 text-sm text-accent-ink underline underline-offset-2 hover:bg-surface-2"
                                href={authHref('/terminos')}
                                target="_blank"
                                rel="noreferrer"
                            >
                                {t('auth.signUp.termsLink')}
                            </a>
                        </li>
                        <li>
                            <a
                                className="flex min-h-11 items-center rounded-lg border border-input px-3 py-2 text-sm text-accent-ink underline underline-offset-2 hover:bg-surface-2"
                                href={authHref('/privacidad')}
                                target="_blank"
                                rel="noreferrer"
                            >
                                {t('auth.signUp.privacyLink')}
                            </a>
                        </li>
                    </ul>
                    {errors.acceptTerms ? (
                        <p id="acceptTerms-error" className="mt-1.5 text-sm leading-5 text-red-400" role="alert">{errors.acceptTerms.message}</p>
                    ) : null}
                </div>

                {formError ? (
                    <div ref={errorRef} tabIndex={-1} id="sign-up-error" role="alert" className="rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-base leading-6 text-red-200 outline-none">
                        <p className="font-medium">{formError.title}</p>
                        <p className="mt-1">{formError.description}</p>
                    </div>
                ) : null}

                <Button type="submit" disabled={!hydrated || isSubmitting || !signUpOpen} className="brand-btn w-full">
                    {isSubmitting ? t('auth.signUp.submitting') : signUpOpen ? t('auth.signUp.submitOpen') : t('auth.signUp.submitClosed')}
                </Button>

                <FooterLink text={t('auth.signUp.haveAccount')} linkText={t('auth.signIn.submit')} href="/sign-in" />
            </form>
            </>)}
        </>
    )
}
export default SignUpForm;

'use client';

import { useForm } from 'react-hook-form';
import { Button } from '@/components/ui/button';
import InputField from '@/components/forms/InputField';
import FooterLink from '@/components/forms/FooterLink';
import {signInWithEmail, verifyTwoFactorTotp} from "@/lib/actions/auth.actions";
import {emailFieldValidation} from "@/lib/validation/email";
import {useRouter} from "next/navigation";
import { isStaleDeploymentError } from "@/lib/errors/stale-deployment";
import { reloadPage } from "@/lib/reload-page";
import Link from "next/link";
import React, {useState} from "react";
import { recoveryHref } from "@/lib/auth/recovery-links";
import type { Locale } from "@/lib/i18n/locale";
import {useT} from "@/lib/i18n/client";
import AccountStatusNotice from "@/components/auth/AccountStatusNotice";
import {pendingStateFromSignInCode, type PendingAccountState} from "@/lib/auth/pending-account";
import SocialSignInButtons from "@/components/auth/SocialSignInButtons";
import type { OAuthProviderId } from "@/lib/auth/oauth-providers";
import { peekSignupIntent, signUpHrefFor, signupIntentFromParams } from "@/lib/auth/signup-intent";

type Props = {
    /** Solo se muestra el enlace de recuperación si el despliegue puede enviar correo. */
    passwordResetAvailable: boolean;
    navigationLocale?: Locale;
    publicSignUpOpen?: boolean;
    /** Ruta interna ya saneada (`safeInternalPath`) a la que volver tras entrar. */
    redirectTo?: string;
    /** Proveedores OAuth configurados en el servidor; vacío = sin botones. */
    oauthProviders?: readonly OAuthProviderId[];
    /** Código de error del callback OAuth (`?error=`), si se volvió de uno. */
    oauthError?: string;
};

const SignInForm = ({ passwordResetAvailable, publicSignUpOpen = false, redirectTo = '/inicio', oauthProviders = [], oauthError, navigationLocale }: Props) => {
    const t = useT();
    const router = useRouter()
    // Primer login tras un alta pendiente: aplicar la intención guardada
    // (destino + pregunta como borrador) una sola vez, salvo que el login
    // ya traiga un destino explícito en ?next=.
    const goAfterSignIn = () => {
        // Solo se mira el destino; la pregunta la consume el Cerebro al
        // llegar a esa ruta (peek/take en GlobalBrain), una sola vez.
        const intent = redirectTo === '/inicio' ? peekSignupIntent() : null;
        const destination = intent?.next ?? redirectTo;
        router.push(destination);
        router.refresh();
    };
    const [twoFactorRequired, setTwoFactorRequired] = useState(false);
    const [accountNotice, setAccountNotice] = useState<PendingAccountState | null>(null);
    const [pendingCredentials, setPendingCredentials] = useState<{ email: string; password: string } | null>(null);
    const [isVerifying, setIsVerifying] = useState(false);
    // El fallo se queda en pantalla como alerta (un toast desaparece antes de poder leerlo y de reintentar).
    const [formError, setFormError] = useState<{ title: string; description: string } | null>(null);
    const failWith = (title: string, description: string, fieldId: string) => {
        setFormError({ title, description });
        document.getElementById(fieldId)?.focus();
    };
    // Sin JS aún no hay onSubmit: un submit nativo haría GET con email y
    // contraseña en la URL. Botón deshabilitado hasta hidratar + method="post".
    const [hydrated, setHydrated] = useState(false);
    React.useEffect(() => { setHydrated(true); }, []);
    const {
        register,
        handleSubmit,
        getValues,
        reset,
        formState: { errors, isSubmitting },
    } = useForm<SignInFormData>({
        defaultValues: {
            email: '',
            password: '',
        },
        mode: 'onBlur',
    });

    const [staleDeployment, setStaleDeployment] = useState(false);
    const reloadButton = React.useRef<HTMLButtonElement>(null);
    React.useEffect(() => {
        if (staleDeployment) reloadButton.current?.focus();
    }, [staleDeployment]);

    const needsReload = (error: unknown) => {
        if (!isStaleDeploymentError(error)) return false;
        // La pestaña apunta a otra versión. No reintentar una acción de
        // acceso ni conservar las credenciales para la página nueva.
        reset();
        setPendingCredentials(null);
        setStaleDeployment(true);
        return true;
    };

    const onSubmit = async (data: SignInFormData) => {
        setFormError(null);
        try {
            const result = await signInWithEmail(data);
            if (result.success) {
                goAfterSignIn();
                return;
            }
            if (result.twoFactorRequired) {
                setPendingCredentials({ email: data.email, password: data.password });
                setTwoFactorRequired(true);
                return;
            }
            // Cuenta pendiente o rechazada: pantalla de estado, no el toast
            // generico (un "credenciales no validas" aqui confunde y filtra el
            // estado de la solicitud).
            const noticeState = pendingStateFromSignInCode(result.code);
            if (noticeState) {
                setAccountNotice(noticeState);
                return;
            }
            failWith(t('auth.signIn.failedTitle'), result.error ?? t('auth.signIn.invalidCredentials'), 'password');
        } catch (e) {
            if (needsReload(e)) return;
            failWith(t('auth.signIn.failedTitle'), e instanceof Error ? e.message : t('auth.signIn.unexpectedError'), 'password');
        }
    }

    const onVerifyTotp = async (totpCode: string) => {
        if (!pendingCredentials) return;
        setFormError(null);
        setIsVerifying(true);
        try {
            const result = await verifyTwoFactorTotp({
                email: pendingCredentials.email,
                password: pendingCredentials.password,
                totpCode,
            });
            if (result.success) {
                goAfterSignIn();
                return;
            }
            failWith(t('auth.twoFactor.failedTitle'), result.error ?? t('auth.twoFactor.invalidCode'), 'totpCode');
        } catch (e) {
            if (needsReload(e)) return;
            failWith(t('auth.twoFactor.failedTitle'), e instanceof Error ? e.message : t('auth.twoFactor.unexpectedError'), 'totpCode');
        } finally {
            setIsVerifying(false);
        }
    }

    if (staleDeployment) {
        return (
            <>
                <h1 className="form-title">{t('auth.signIn.welcomeTitle')}</h1>
                <p id="sign-in-error" role="alert" className="mb-5 text-base leading-6 text-gray-300">{t('errors.friendly.stale')}</p>
                <Button ref={reloadButton} type="button" className="brand-btn w-full" aria-describedby="sign-in-error" onClick={reloadPage}>
                    {t('errors.friendly.reload')}
                </Button>
            </>
        );
    }

    if (accountNotice) {
        return (
            <AccountStatusNotice
                state={accountNotice}
                onBack={() => setAccountNotice(null)}
            />
        );
    }

    if (twoFactorRequired) {
        return (
            <React.Fragment key="two-factor">
                <h1 className="form-title">{t('auth.twoFactor.title')}</h1>
                <p className="text-base leading-6 text-gray-400 mb-5">
                    {t('auth.twoFactor.subtitle')}
                </p>

                <form method="post" onSubmit={handleSubmit((_data) => onVerifyTotp(getValues('totpCode') ?? ''))} className="space-y-4">
                                    <InputField
                                        name="totpCode"
                                        label={t('auth.twoFactor.codeLabel')}
                                        placeholder="000000"
                                        autoComplete="one-time-code"
                                        register={register}
                                        error={errors.totpCode}
                                        validation={{
                                            required: t('auth.twoFactor.codeRequired'),
                                            pattern: {
                                                value: /^\d{6}$/,
                                                message: t('auth.twoFactor.codeLength')
                                            }
                                        }}
                                    />


                    {formError ? (
                        <div id="sign-in-error" role="alert" className="rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-base leading-6 text-red-200">
                            <p className="font-medium">{formError.title}</p>
                            <p className="mt-1">{formError.description}</p>
                        </div>
                    ) : null}

                    <Button type="submit" disabled={!hydrated || isVerifying} className="brand-btn w-full">
                        {isVerifying ? t('auth.twoFactor.verifying') : t('auth.twoFactor.submit')}
                    </Button>

                    <button
                        type="button"
                        className="min-h-11 w-full text-center text-base text-gray-400 hover:text-gray-300"
                        onClick={() => {
                            setTwoFactorRequired(false);
                            setPendingCredentials(null);
                            setFormError(null);
                        }}
                    >
                        {t('auth.twoFactor.back')}
                    </button>
                </form>
            </React.Fragment>
        );
    }

    return (
        <React.Fragment key="credentials">
            <h1 className="form-title !mb-2">{t('auth.signIn.welcomeTitle')}</h1>
            {/* Una sola nota de estado: el subtitulo anterior repetia lo
                mismo que esta linea (aprobacion manual / bajo solicitud) y
                empujaba el boton fuera del primer pantallazo en 360x700. */}
            <p className="mb-5 text-base leading-6 text-gray-400">{t(publicSignUpOpen ? 'auth.signIn.accessOpen' : 'auth.signIn.accessClosed')}</p>

            {oauthError ? (
                <div role="alert" className="mb-5 rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-base leading-6 text-red-200">
                    <p className="font-medium">{t('auth.social.errorTitle')}</p>
                    <p className="mt-1">{t(oauthError === 'account_not_linked' ? 'auth.social.errorNotLinked' : oauthError === 'email_not_verified' ? 'auth.social.errorEmailNotVerified' : 'auth.social.errorGeneric')}</p>
                </div>
            ) : null}

            <SocialSignInButtons
                providers={oauthProviders}
                callbackURL={redirectTo}
                errorCallbackURL={redirectTo === '/inicio' ? '/sign-in' : `/sign-in?next=${encodeURIComponent(redirectTo)}`}
            />

            <form method="post" onSubmit={handleSubmit(onSubmit)} className="space-y-4">
                <InputField
                    name="email"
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
                    placeholder={t('auth.signIn.passwordPlaceholder')}
                    type="password"
                    register={register}
                    error={errors.password}
                    validation={{ required: t('auth.signIn.passwordRequired'), minLength: { value: 8, message: t('auth.signIn.passwordMinLength') } }}
                />

                {passwordResetAvailable ? (
                    <div className="text-right">
                        <Link
                            className="inline-flex min-h-11 items-center text-base text-gray-400 underline-offset-4 transition-colors hover:text-teal-300 hover:underline"
                            href={recoveryHref('/forgot-password', navigationLocale)}
                        >
                            {t('auth.signIn.forgotLink')}
                        </Link>
                    </div>
                ) : null}


                {formError ? (
                    <div id="sign-in-error" role="alert" className="rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-base leading-6 text-red-200">
                        <p className="font-medium">{formError.title}</p>
                        <p className="mt-1">{formError.description}</p>
                    </div>
                ) : null}

                <Button type="submit" disabled={!hydrated || isSubmitting} className="brand-btn w-full">
                    {isSubmitting ? t('auth.signIn.submitting') : t('auth.signIn.submit')}
                </Button>

                <FooterLink text={t('auth.signIn.noAccount')} linkText={publicSignUpOpen ? t('auth.signIn.createAccount') : t('auth.signIn.requestAccess')} href={signUpHrefFor(signupIntentFromParams({ next: redirectTo }))} />
            </form>
        </React.Fragment>
    );
};
export default SignInForm;

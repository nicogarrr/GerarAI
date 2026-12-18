import SignInForm from '@/components/forms/SignInForm';
import { isPasswordResetEmailConfigured } from '@/lib/auth/email';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { isLocale } from '@/lib/i18n/locale';
import { safeInternalPath } from '@/lib/auth/safe-redirect';
import { configuredOAuthProviderIds } from '@/lib/auth/oauth-providers';

// `isPasswordResetEmailConfigured` lee SMTP del servidor: el formulario de
// cliente recibe el dato ya resuelto y no muestra un enlace de recuperación
// que este despliegue no puede atender.
export const dynamic = 'force-dynamic';

type Props = {
    searchParams: Promise<{ next?: string | string[]; error?: string | string[]; lang?: string | string[] }>;
};

export default async function SignIn({ searchParams }: Props) {
    // `?next=` lo pone el middleware con la ruta pedida sin sesión. Se sanea
    // aquí (solo rutas internas) y el formulario vuelve a ella tras entrar.
    const { next, error, lang } = await searchParams;
    return (
        <SignInForm
            navigationLocale={isLocale(lang) ? lang : undefined}
            passwordResetAvailable={isPasswordResetEmailConfigured()}
            publicSignUpOpen={isPublicSignUpOpen()}
            redirectTo={safeInternalPath(next)}
            oauthProviders={configuredOAuthProviderIds(process.env)}
            oauthError={typeof error === 'string' ? error : undefined}
        />
    );
}

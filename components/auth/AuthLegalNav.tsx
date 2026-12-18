'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useAuthPublicHref } from '@/components/auth/AuthNavigationLocale';

type Props = {
    ariaLabel: string;
    privacyLabel: string;
    termsLabel: string;
    methodologyLabel: string;
};

/**
 * Pie legal del shell de acceso. En /sign-up no se renderiza: el checkbox
 * de consentimiento ya enlaza Términos y Privacidad, y repetirlos en el
 * pie (con Metodología) duplicaba los mismos destinos en la misma pantalla.
 */
export default function AuthLegalNav({ ariaLabel, privacyLabel, termsLabel, methodologyLabel }: Props) {
    const pathname = usePathname();
    const authHref = useAuthPublicHref();
    if (pathname === '/sign-up') return null;

    return (
        <nav aria-label={ariaLabel} className="flex flex-wrap gap-x-5 gap-y-1 pb-[max(1rem,env(safe-area-inset-bottom))] text-sm text-gray-500 lg:pb-8">
            <Link className="inline-flex min-h-11 items-center hover:text-teal-300 hover:underline" href={authHref('/privacidad')}>
                {privacyLabel}
            </Link>
            <Link className="inline-flex min-h-11 items-center hover:text-teal-300 hover:underline" href={authHref('/terminos')}>
                {termsLabel}
            </Link>
            <Link className="inline-flex min-h-11 items-center hover:text-teal-300 hover:underline" href={authHref('/metodologia')}>
                {methodologyLabel}
            </Link>
        </nav>
    );
}

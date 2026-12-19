import Link from 'next/link';
import type { ReactNode } from 'react';

/** Aviso ámbar de los formularios de autenticación (recuperación sin SMTP,
 *  enlace de restablecimiento inválido): misma caja y tipografía. */
export function AuthFormNotice({ title, children }: { title: ReactNode; children: ReactNode }) {
    return (
        <div className="rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4 text-sm text-ink-emphasis">
            <p className="font-medium">{title}</p>
            <p className="mt-1">{children}</p>
        </div>
    );
}

/** Resultado de un formulario de autenticación: alerta roja si es error,
 *  status neutro al no confirmar una acción. */
export function AuthFormResult({ message, isError, id, neutral = false }: { message: string | null; isError: boolean; id?: string; neutral?: boolean }) {
    if (!message) return null;
    return (
        <p
            id={id}
            className={`text-sm ${isError ? 'text-feedback-error-ink' : neutral ? 'text-ink-muted' : 'text-chrome-level'}`}
            role={isError ? 'alert' : 'status'}
        >
            {message}
        </p>
    );
}

/** Pie discreto con enlace de regreso (los dos formularios de recuperación
 *  enlazan a /sign-in con la misma presentación). */
export function AuthFormFooterLink({ href, children }: { href: string; children: ReactNode }) {
    return (
        <p className="text-sm text-ink-muted">
            <Link className="inline-flex min-h-11 items-center underline hover:text-accent-ink" href={href}>{children}</Link>
        </p>
    );
}

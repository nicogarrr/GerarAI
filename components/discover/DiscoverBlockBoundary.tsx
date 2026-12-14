'use client';

import { Component, type ReactNode } from 'react';
import { useT } from '@/lib/i18n/client';

/**
 * Límite de error por bloque de /discover (auditoría 6,2/10: «Ideas falló»).
 * Los bloques ya declaran sus errores de datos, pero una excepción al
 * renderizar uno (p. ej. Ideas) subía al error.tsx de (root) y sustituía el
 * hub entero. Con este límite solo cae el bloque afectado, con motivo en
 * lenguaje claro y reintento; el resto de la página sigue usable.
 */
class Boundary extends Component<
    { title: string; unavailable: string; retry: string; children: ReactNode },
    { failed: boolean }
> {
    state = { failed: false };

    static getDerivedStateFromError(): { failed: boolean } {
        return { failed: true };
    }

    componentDidCatch(error: Error): void {
        console.error('Discover block failed', error);
    }

    render(): ReactNode {
        if (!this.state.failed) return this.props.children;
        return (
            <section className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4" role="alert">
                <h2 className="text-lg font-semibold tracking-tight text-gray-100">{this.props.title}</h2>
                <p className="mt-2 text-sm text-gray-400">
                    <span>{this.props.unavailable}</span>{' '}
                    <button
                        type="button"
                        onClick={() => this.setState({ failed: false })}
                        className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200"
                    >
                        {this.props.retry}
                    </button>
                </p>
            </section>
        );
    }
}

export function DiscoverBlockBoundary({ title, children }: { title: string; children: ReactNode }) {
    const t = useT();
    return (
        <Boundary title={title} unavailable={t('discover.ideas.unavailable')} retry={t('discover.ideas.retry')}>
            {children}
        </Boundary>
    );
}

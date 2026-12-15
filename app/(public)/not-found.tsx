import type { Metadata } from 'next';

import NotFoundContent from '@/components/errors/NotFoundContent';

// El layout público ya pone cabecera y navegación; aquí solo va el
// contenido del 404. Componente explícito (no re-export) para que el
// límite renderice en SSR dentro del árbol público: un ticker no curado
// o una ruta pública inexistente deben servir este texto en el HTML
// inicial, no una carcasa vacía (retest 2026-12-15).
export const metadata: Metadata = {
    robots: { index: false, follow: false },
};

export default function PublicNotFound() {
    return <NotFoundContent />;
}

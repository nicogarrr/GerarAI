'use client';

import { RouteErrorView } from '@/components/errors/RouteErrorView';

/**
 * Límite propio del Grafo (A19): si la ruta rompe (en A12 rompía de forma
 * determinista, referencia 1174495047, y por eso no está enlazada en el
 * menú ni en las pestañas de Biblioteca), el usuario cae aquí con
 * reintento y salida a Biblioteca, no en el error genérico de la raíz.
 * Re-enlazar el Grafo exige antes la verificación con sesión del informe
 * A19 (pinta con datos reales en producción); este límite hace segura esa
 * comprobación y cualquier enlace futuro.
 */
export default function KnowledgeGraphError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <RouteErrorView
      error={error}
      reset={reset}
      fallback={{ href: '/knowledge', labelKey: 'nav.items.knowledge' }}
    />
  );
}

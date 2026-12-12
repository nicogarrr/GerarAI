import Link from 'next/link';
import { CircleHelp } from 'lucide-react';

/**
 * Ayuda contextual en el punto de duda: enlace discreto al recorrido
 * guiado de /help (ancla #recorrido-<id>) desde la pantalla real.
 * La etiqueta la pone la página con su i18n; aquí solo forma y destino.
 */
export function JourneyHelpLink({ journey, label }: { journey: string; label: string }) {
  return (
    <Link
      href={`/help#recorrido-${journey}`}
      className="inline-flex min-h-11 items-center gap-1.5 text-sm text-gray-400 underline decoration-dotted underline-offset-4 transition-colors hover:text-teal-300"
    >
      <CircleHelp aria-hidden="true" className="h-4 w-4 shrink-0" />
      {label}
    </Link>
  );
}

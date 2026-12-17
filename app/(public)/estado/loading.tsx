import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto de /estado. Sin uno propio heredaba el genérico del área
 * pública (hero 16/9 + tres tarjetas de la landing): mientras el servidor
 * espera la sonda (hasta 3 s) la página que informa de una caída pintaba
 * cajas negras vacías, sin un solo texto visible —el aviso de carga es
 * sr-only— y con una forma que no se parecía en nada a la página real.
 *
 * Aquí se pinta ya el título y la explicación reales y el panel con
 * «Comprobando…» y cada componente por su nombre: lo único que falta es
 * el estado de cada fila, que es justo lo que la sonda está comprobando.
 * Mismo `main` y mismo panel que app/(public)/estado/page.tsx para que
 * no haya salto al llegar el estado.
 *
 * A14 (rendimiento): TimedFallback 15 s, mismo plazo que el resto de
 * esqueletos de ruta; pasado el plazo, error declarado con reintento en
 * vez de esqueleto sin fin.
 */
export default async function Loading() {
    const ti = await getT();
    // Claves literales (no plantilla) para que el chequeo i18n vea cada uso,
    // mismo criterio que componentLabel en ServiceStatus.
    const components = [
        ti('help.status.components.web'),
        ti('help.status.components.auth'),
        ti('help.status.components.engine'),
        ti('help.status.components.database'),
        ti('help.status.components.schema'),
        ti('help.status.components.scheduler'),
        ti('help.status.components.redis'),
        ti('help.status.components.search'),
        ti('help.status.components.storage'),
        ti('help.status.components.pool'),
        ti('help.status.components.queues'),
        ti('help.status.components.news'),
        ti('help.status.components.notifications'),
        ti('help.status.components.providers'),
        ti('help.status.components.embeddings'),
        ti('help.status.components.llm'),
    ];
    return (
        <TimedFallback
            description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
            retryLabel={ti('common.actions.retry')}
            skeleton={
                <LoadingShell
                    label={ti('common.states.loading')}
                    className="mx-auto w-full max-w-2xl px-4 py-12"
                >
                    <h1 className="text-3xl font-bold text-ink-heading">{ti('help.status.title')}</h1>
                    <p className="mt-2 text-ink-secondary">{ti('help.status.text')}</p>
                    <div className="mt-8 rounded-lg border border-theme-separator/50 bg-surface-2/60 p-6">
                        <p className="flex items-center gap-3 text-base text-ink-emphasis">
                            <span aria-hidden="true" className="inline-block h-3 w-3 shrink-0 animate-pulse rounded-full bg-gray-500" />
                            {ti('help.status.loading')}
                        </p>
                        <h2 className="mt-6 text-sm font-semibold tracking-wide text-chrome-ink uppercase">
                            {ti('help.status.componentsTitle')}
                        </h2>
                        <ul className="mt-3 divide-y divide-theme-separator/50">
                            {components.map((name) => (
                                <li
                                    key={name}
                                    className="flex min-h-11 items-center justify-between gap-3 py-2 text-sm"
                                >
                                    <span className="text-ink-emphasis">{name}</span>
                                    <Skeleton className="h-3 w-20 shrink-0" />
                                </li>
                            ))}
                        </ul>
                    </div>
                </LoadingShell>
            }
            title={ti('ui.system.timedOutTitle')}
        />
    );
}

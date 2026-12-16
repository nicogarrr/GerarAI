'use client';

import Link from 'next/link';

import ExperienceModeForm from '@/components/settings/ExperienceModeForm';
import TextSizeForm from '@/components/settings/TextSizeForm';
import UsernameForm from '@/components/settings/UsernameForm';
import { FIRST_RUN_ROUTE } from '@/lib/home/first-run';
import { useT } from '@/lib/i18n/client';

/**
 * Primera entrada: la pantalla que ve quien acaba de ser aprobado y
 * todavía no ha elegido nivel de detalle. Sustituye al panel completo
 * (que para un principiante era una pared de tarjetas sin un «empieza
 * aquí») por una ruta corta en lenguaje llano:
 *
 * 1. Qué es esto, en dos frases.
 * 2. Paso 1 de 2, la única acción principal: elección de nivel
 *    (Simple / Intermedio / Experto) SIN ninguna opción
 *    preseleccionada. Al elegir, la guía se queda (`?guia=1`) con el
 *    nivel guardado: no expulsa al panel completo.
 * 3. Riesgo y diversificación antes que cualquier cifra: invertir
 *    puede hacer perder dinero y repartir entre varias empresas
 *    reduce el daño si una va mal.
 * 4. Paso 2 de 2: tres pasos cortos con enlace directo y, al final,
 *    la entrada al panel cuando la persona quiera.
 *
 * Quien ya conoce la app puede saltar al panel con «Ver el panel
 * completo» (`/inicio?panel=1`), que no guarda ningún nivel por él.
 */
export default function FirstRunGuide({
    username = null,
    experienceMode = null,
}: {
    username?: string | null;
    /** Nivel ya elegido (cuenta o cookie) al seguir en la guía con ?guia=1. */
    experienceMode?: string | null;
} = {}) {
    const t = useT();
    return (
        <section aria-labelledby="first-run-title" className="mx-auto w-full max-w-3xl min-w-0">
            <p className="text-base font-semibold uppercase tracking-wide text-teal-300">
                {t('home.firstRun.eyebrow')}
            </p>
            <h1 id="first-run-title" className="mt-1 text-2xl font-semibold leading-8 text-gray-50 sm:text-3xl sm:leading-9">
                {t('home.firstRun.title')}
            </h1>
            <p className="mt-2 text-base leading-6 text-gray-300">{t('home.firstRun.summary')}</p>

            {/* Sin salto al panel aqui arriba: competia con la accion
                principal y ya esta, una sola vez, al final de la guia. */}
            <p className="mt-5 text-base font-semibold uppercase tracking-wide text-teal-300">
                {t('home.firstRun.progressLevel')}
            </p>
            <div className="mt-3 rounded-lg border border-teal-500/30 bg-teal-500/5 p-4">
                <ExperienceModeForm initial={experienceMode} variant="onboarding" />
            </div>

            <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2 p-4" data-testid="onboarding-text-size">
                <h2 className="mb-3 text-base font-semibold leading-6 text-gray-100">
                    {t('settings.textSize.title')}
                </h2>
                <TextSizeForm initial={null} />
            </div>

            <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2 p-4">
                <h2 className="text-base font-semibold leading-6 text-gray-100">
                    {t('home.firstRun.riskTitle')}
                </h2>
                <ul className="mt-2 list-disc space-y-2 pl-5 text-base leading-6 text-gray-300">
                    <li>{t('home.firstRun.riskLoss')}</li>
                    <li>{t('home.firstRun.riskDiversify')}</li>
                    <li>{t('home.firstRun.riskResearch')}</li>
                </ul>
            </div>

            {/* Cuentas sin username (antiguas u OAuth, que no pasan por el
                alta con nombre): elegirlo en la primera entrada, no al
                chocar con el bloqueo en foro/comunidad/tesis. No bloquea
                el resto del onboarding: se puede seguir sin él. */}
            {!username && (
                <div className="mt-4 rounded-lg border border-gray-700/60 bg-surface-2 p-4" data-testid="onboarding-username">
                    <UsernameForm initial={null} />
                </div>
            )}

            <p className="mt-6 text-base font-semibold uppercase tracking-wide text-teal-300">
                {t('home.firstRun.progressRoute')}
            </p>
            <h2 className="mt-2 text-base font-semibold leading-6 text-gray-100">
                {t('home.firstRun.routeTitle')}
            </h2>
            <ol className="mt-3 space-y-2">
                {FIRST_RUN_ROUTE.map((step, index) => (
                    <li
                        key={step.key}
                        className="grid min-h-11 grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-1 rounded-lg border border-gray-700/40 bg-surface-2 p-3 sm:grid-cols-[auto_minmax(0,1fr)_auto]"
                    >
                        <span
                            aria-hidden="true"
                            className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-teal-400/50 text-base font-semibold text-teal-200"
                        >
                            {index + 1}
                        </span>
                        <div className="min-w-0">
                            <p className="text-base font-medium leading-6 text-gray-100">
                                {t(step.titleKey)}
                            </p>
                            <p className="text-base leading-6 text-gray-400">
                                {t(step.bodyKey)}
                            </p>
                        </div>
                        <Link
                            href={step.href}
                            className="col-start-2 inline-flex min-h-11 min-w-11 items-center justify-self-start text-base font-medium text-teal-300 hover:text-teal-200 sm:col-start-auto"
                        >
                            {t(step.ctaKey)}
                        </Link>
                    </li>
                ))}
            </ol>

            <div className="mt-5 rounded-lg border border-teal-500/30 bg-teal-500/5 p-4">
                <p className="text-base leading-6 text-gray-300">{t('home.firstRun.panelBody')}</p>
                <Link
                    href="/inicio?panel=1"
                    className="mt-3 inline-flex min-h-12 w-full items-center justify-center rounded-lg border border-teal-400/60 px-4 py-2 text-base font-medium text-teal-200 hover:border-teal-300 sm:w-auto"
                >
                    {t('home.firstRun.skipCta')}
                </Link>
            </div>
        </section>
    );
}

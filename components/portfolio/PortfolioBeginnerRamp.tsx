'use client';

import { useT } from '@/lib/i18n/client';
import { useExperienceMode } from '@/components/ui/experience-mode';

/**
 * Misma pantalla, densidad progresiva por perfil (auditoría
 * principiante 3/10, 50 poco móvil 4/10): Cartera e Inicio acumulaban
 * jerga de experto (G/P, coste medio, valor justo, deuda de margen)
 * sin decir qué mirar primero ni qué significa un guion.
 *
 * - Simple: resumen llano y siguiente paso, visibles sin tocar, y la
 *   guía por nivel tras un desplegable táctil de 44 px.
 * - Intermedio: solo el resumen llano breve, sin siguiente paso ni guía.
 * - Experto: nada; sin «En llano» en cada visita.
 * El texto no repite cifras: explica cómo leer las ya pintadas encima.
 * Sin scroll horizontal: ancho completo, min-w-0 y palabras que rompen.
 */
export default function PortfolioBeginnerRamp() {
    const ti = useT();
    const mode = useExperienceMode();
    if (mode === 'avanzado') return null;
    const beginnerSteps = [
        ti('portfolio.beginner.stepTotal'),
        ti('portfolio.beginner.stepGain'),
        ti('portfolio.beginner.stepFairValue'),
    ];
    return (
        <div
            className="min-w-0 rounded-xl border border-gray-700/50 bg-gray-900/40 px-3 py-2"
            data-testid="portfolio-beginner-ramp"
        >
            <p className="break-words text-sm leading-6 text-gray-200">
                {ti('portfolio.beginner.summary')}
            </p>
            {mode === 'principiante' ? (
                <p className="break-words text-sm leading-6 text-gray-400">
                    {ti('portfolio.beginner.nextStep')}
                </p>
            ) : null}
            {mode === 'principiante' ? (
            <details className="min-w-0">
                <summary className="flex min-h-[44px] cursor-pointer items-center break-words text-sm font-medium text-teal-300">
                    {ti('portfolio.beginner.levelsTitle')}
                </summary>
                <div className="space-y-3 break-words pb-3 text-sm leading-6 text-gray-300">
                    <section className="min-w-0">
                        <h3 className="font-semibold text-gray-100">{ti('portfolio.beginner.levelBeginner')}</h3>
                        <ol className="list-decimal space-y-1 pl-5">
                            {beginnerSteps.map((step) => (
                                <li key={step} className="min-w-0">{step}</li>
                            ))}
                        </ol>
                    </section>
                    <section className="min-w-0">
                        <h3 className="font-semibold text-gray-100">{ti('portfolio.beginner.levelIntermediate')}</h3>
                        <p>{ti('portfolio.beginner.intermediate')}</p>
                    </section>
                    <section className="min-w-0">
                        <h3 className="font-semibold text-gray-100">{ti('portfolio.beginner.levelExpert')}</h3>
                        <p>{ti('portfolio.beginner.expert')}</p>
                    </section>
                </div>
            </details>
            ) : null}
        </div>
    );
}

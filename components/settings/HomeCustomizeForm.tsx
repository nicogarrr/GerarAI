'use client';

import { useRef, useState } from 'react';
import { ArrowDown, ArrowUp, Columns2 } from 'lucide-react';
import { useT } from '@/lib/i18n/client';
import {
    DEFAULT_HOME_LAYOUT, HOME_VIEWS, homePresetLayout, isHomeBlockHalfWidth, moveHomeBlock,
    parseHomeLayout, serializeHomeLayout, toggleHomeBlock, toggleHomeBlockWidth,
    type HomeBlock, type HomeLayout, type HomePresetView,
} from '@/lib/home/home-layout';

/**
 * «Personalizar Inicio» en Ajustes > Perfil (orden 2026-12-19: los
 * controles que cambian la app viven solo en Ajustes, no en Inicio):
 * vista preset o ajuste fino (mostrar/ocultar y subir/bajar cada bloque,
 * sin arrastrar: funciona con teclado y en móvil). Cada cambio se guarda
 * en la cuenta; si el guardado falla se dice y se puede reintentar,
 * nunca se finge guardado. Inicio solo pinta el layout guardado.
 */
export default function HomeCustomizeForm({ initialLayout }: { initialLayout?: string | null }) {
    const t = useT();
    const [layout, setLayout] = useState<HomeLayout>(
        () => parseHomeLayout(initialLayout) ?? DEFAULT_HOME_LAYOUT,
    );
    const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
    const saveSeq = useRef(0);
    const saveQueue = useRef(Promise.resolve());

    const onApply = (next: HomeLayout) => {
        setLayout(next);
        const spec = serializeHomeLayout(next);
        const seq = ++saveSeq.current;
        setSaveState('saving');
        // Solo una escritura en vuelo. Si se reordena varias veces, guardar
        // únicamente la última edición pendiente después de la anterior.
        saveQueue.current = saveQueue.current.then(async () => {
            if (seq !== saveSeq.current) return;
            try {
                const { updateHomeLayout } = await import('@/lib/actions/home-layout.actions');
                const result = await updateHomeLayout(spec);
                if (saveSeq.current === seq) setSaveState(result.ok ? 'saved' : 'error');
            } catch {
                if (saveSeq.current === seq) setSaveState('error');
            }
        });
    };
    const onRetry = () => onApply(layout);
    const presetViews = HOME_VIEWS.filter((view): view is HomePresetView => view !== 'personalizada');
    // Claves explícitas (no plantilla): el guard i18n las ve y el tipado
    // impide pedir una clave que no exista en el diccionario.
    const blockName = (block: HomeBlock) => t(({
        today: 'home.customize.blocks.today',
        market: 'home.customize.blocks.market',
        portfolio: 'home.customize.blocks.portfolio',
        onboarding: 'home.customize.blocks.onboarding',
        attention: 'home.customize.blocks.attention',
        alerts: 'home.customize.blocks.alerts',
        calendar: 'home.customize.blocks.calendar',
        watchlist: 'home.customize.blocks.watchlist',
        opportunities: 'home.customize.blocks.opportunities',
        news: 'home.customize.blocks.news',
    } as const)[block]);
    const viewName = (view: HomePresetView) => t(({
        completa: 'home.customize.views.completa',
        cartera: 'home.customize.views.cartera',
        mercado: 'home.customize.views.mercado',
        decisiones: 'home.customize.views.decisiones',
        minima: 'home.customize.views.minima',
    } as const)[view]);
    const moveButtonClass = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-surface-2 hover:text-teal-200 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-gray-400';
    return (
        <div id="home-customize-panel">
                <p className="text-base font-medium text-gray-300" id="home-customize-view-label">{t('home.customize.viewLabel')}</p>
                <div className="mt-2 flex flex-wrap gap-2" role="group" aria-labelledby="home-customize-view-label">
                    {presetViews.map((view) => (
                        <button
                            key={view}
                            type="button"
                            aria-pressed={layout.view === view}
                            onClick={() => onApply(homePresetLayout(view))}
                            className={layout.view === view
                                ? 'inline-flex min-h-11 items-center rounded-lg border border-teal-500/60 bg-teal-500/10 px-3 text-base font-medium text-teal-200'
                                : 'inline-flex min-h-11 items-center rounded-lg border border-gray-700/60 px-3 text-base text-gray-300 transition-colors hover:border-teal-700/60 hover:text-teal-200'}
                        >
                            {viewName(view)}
                        </button>
                    ))}
                    {layout.view === 'personalizada' ? (
                        <span aria-current="true" className="inline-flex min-h-11 items-center rounded-lg border border-teal-500/60 bg-teal-500/10 px-3 text-base font-medium text-teal-200">
                            {t('home.customize.views.personalizada')}
                        </span>
                    ) : null}
                </div>

                <p className="mt-4 text-base font-medium text-gray-300" id="home-customize-blocks-label">{t('home.customize.blocksLabel')}</p>
                <ul className="mt-2 divide-y divide-gray-700/40" aria-labelledby="home-customize-blocks-label">
                    {layout.order.map((block, index) => {
                        const visible = !layout.hidden.includes(block);
                        const name = blockName(block);
                        return (
                            <li key={block} className="flex items-center gap-1 py-1">
                                <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-center gap-3 text-base text-gray-200">
                                    <input
                                        type="checkbox"
                                        checked={visible}
                                        aria-label={t('home.customize.showBlock', { block: name })}
                                        onChange={() => onApply(toggleHomeBlock(layout, block))}
                                        className="h-5 w-5 shrink-0 accent-teal-400"
                                    />
                                    <span className={visible ? 'min-w-0 wrap-anywhere' : 'min-w-0 wrap-anywhere text-gray-500'}>{name}</span>
                                </label>
                                <button
                                    type="button"
                                    aria-label={t(isHomeBlockHalfWidth(layout, block) ? 'home.customize.fullWidth' : 'home.customize.halfWidth', { block: name })}
                                    aria-pressed={isHomeBlockHalfWidth(layout, block)}
                                    disabled={!visible}
                                    onClick={() => onApply(toggleHomeBlockWidth(layout, block))}
                                    className={isHomeBlockHalfWidth(layout, block)
                                        ? 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg bg-teal-400/10 text-teal-300 transition-colors disabled:cursor-not-allowed disabled:opacity-30'
                                        : moveButtonClass}
                                >
                                    <Columns2 aria-hidden="true" className="h-4 w-4" />
                                </button>
                                <button
                                    type="button"
                                    aria-label={t('home.customize.moveUp', { block: name })}
                                    disabled={index === 0}
                                    onClick={() => onApply(moveHomeBlock(layout, block, -1))}
                                    className={moveButtonClass}
                                >
                                    <ArrowUp aria-hidden="true" className="h-4 w-4" />
                                </button>
                                <button
                                    type="button"
                                    aria-label={t('home.customize.moveDown', { block: name })}
                                    disabled={index === layout.order.length - 1}
                                    onClick={() => onApply(moveHomeBlock(layout, block, 1))}
                                    className={moveButtonClass}
                                >
                                    <ArrowDown aria-hidden="true" className="h-4 w-4" />
                                </button>
                            </li>
                        );
                    })}
                </ul>

                <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
                    <button
                        type="button"
                        onClick={() => onApply(DEFAULT_HOME_LAYOUT)}
                        className="inline-flex min-h-11 items-center text-base text-gray-400 underline underline-offset-2 hover:text-teal-200"
                    >
                        {t('home.customize.reset')}
                    </button>
                    <p className="text-base text-gray-500" aria-live="polite">
                        {saveState === 'saving' ? t('home.customize.saving')
                            : saveState === 'saved' ? t('home.customize.saved')
                                : saveState === 'error' ? t('home.customize.saveError')
                                    : null}
                    </p>
                    {saveState === 'error' ? (
                        <button
                            type="button"
                            onClick={onRetry}
                            className="inline-flex min-h-11 items-center text-base text-teal-300 underline underline-offset-2 hover:text-teal-200"
                        >
                            {t('home.customize.retry')}
                        </button>
                    ) : null}
                </div>
        </div>
    );
}

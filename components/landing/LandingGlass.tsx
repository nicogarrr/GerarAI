'use client';

import {
    Children,
    cloneElement,
    useEffect,
    useState,
    type ComponentType,
    type ReactElement,
    type ReactNode,
} from 'react';

/**
 * Acentos Liquid Glass de la landing, diferidos (A18 rendimiento).
 *
 * El motor de cristal (engine + glass-layer + dom-snapshot, WebGL) viajaba
 * en el JS de primera carga de la portada publica: 66,3 KB gzip de los
 * 106,6 KB de la ruta (presupuesto 41 KB, build main 20a3fb097). Es un
 * acento decorativo sobre controles que ya funcionan sin el: el propio
 * diseno base de liquid-glass sin WebGL2 es CSS plano.
 *
 * Aqui se pinta primero ese CSS plano (SSR incluido: CTA, tarjetas y
 * etiquetas visibles y clicables desde el primer byte) y el cristal se
 * importa tras la hidratacion, en idle. Si la importacion falla, la
 * landing se queda en el diseno base, nunca en blanco.
 */

type GlassModule = {
    GlassButton: ComponentType<Record<string, unknown>>;
    GlassCard: ComponentType<Record<string, unknown>>;
    GlassBadge: ComponentType<Record<string, unknown>>;
};

let glassPromise: Promise<GlassModule> | null = null;

function loadGlass(): Promise<GlassModule> {
    glassPromise ??= Promise.all([
        import('@/components/liquid-glass/glass-button'),
        import('@/components/liquid-glass/glass-card'),
        import('@/components/liquid-glass/glass-badge'),
    ]).then(([button, card, badge]) => ({
        GlassButton: button.GlassButton as GlassModule['GlassButton'],
        GlassCard: card.GlassCard as GlassModule['GlassCard'],
        GlassBadge: badge.GlassBadge as GlassModule['GlassBadge'],
    }));
    return glassPromise;
}

function useGlass(): GlassModule | null {
    const [glass, setGlass] = useState<GlassModule | null>(null);
    useEffect(() => {
        // El motor de cristal es un acento decorativo: en móvil, con ahorro
        // de datos o con movimiento reducido no se descarga (66 KB gzip) y
        // la landing se queda en su diseño base CSS, que es el diseño real.
        const connection = (navigator as { connection?: { saveData?: boolean } }).connection;
        if (
            connection?.saveData
            || window.matchMedia('(prefers-reduced-motion: reduce)').matches
            || !window.matchMedia('(min-width: 1024px) and (pointer: fine)').matches
        ) return;
        let cancelled = false;
        const start = () => {
            loadGlass()
                .then((mod) => {
                    if (!cancelled) setGlass(mod);
                })
                .catch(() => {
                    // Sin cristal la landing queda en su diseno base CSS.
                });
        };
        const idle = window.requestIdleCallback?.(start, { timeout: 2000 });
        const timer = idle === undefined ? window.setTimeout(start, 200) : undefined;
        return () => {
            cancelled = true;
            if (idle !== undefined) window.cancelIdleCallback?.(idle);
            if (timer !== undefined) window.clearTimeout(timer);
        };
    }, []);
    return glass;
}

export type LandingGlassButtonProps = {
    asChild?: boolean;
    className?: string;
    icon?: ReactNode;
    material?: 'clear' | 'tinted';
    size?: 'lg';
    children: ReactNode;
};

// Mismas clases base que GlassButton pinta antes de que el cristal dibuje
// (y para siempre sin WebGL2): el fallback no es un hueco, es el diseno base.
const BUTTON_BASE =
    'inline-flex shrink-0 cursor-pointer items-center justify-center rounded-full font-semibold whitespace-nowrap select-none outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 h-12 gap-2 px-6 text-[15px] [&_svg]:size-[18px] [&_svg]:shrink-0';
const BUTTON_CLEAR =
    'border border-black/10 bg-white/60 text-neutral-900 shadow-sm backdrop-blur-md dark:border-white/15 dark:bg-white/10 dark:text-white';

export function LandingGlassButton({ children, className = '', icon, material = 'clear', ...rest }: LandingGlassButtonProps) {
    const glass = useGlass();
    if (glass) {
        const GlassButton = glass.GlassButton;
        return (
            <GlassButton className={className} icon={icon} material={material} {...rest}>
                {children}
            </GlassButton>
        );
    }
    const child = Children.only(children) as ReactElement<{ className?: string; children?: ReactNode }>;
    return cloneElement(
        child,
        {
            className: `${BUTTON_BASE} ${material === 'clear' ? BUTTON_CLEAR : ''} ${child.props.className ?? ''} ${className}`,
        } as Record<string, unknown>,
        <>
            {child.props.children}
            {icon}
        </>,
    );
}

export type LandingGlassCardProps = {
    className?: string;
    material?: 'clear' | 'tinted';
    children: ReactNode;
};

export function LandingGlassCard({ children, className = '', material = 'tinted' }: LandingGlassCardProps) {
    const glass = useGlass();
    if (glass) {
        const GlassCard = glass.GlassCard;
        return (
            <GlassCard className={className} material={material}>
                {children}
            </GlassCard>
        );
    }
    // GlassCard tinted no anade fondo propio: la tarjeta ya trae el suyo
    // en className (borde, bg-black/20, padding), igual que sin WebGL2.
    return <div className={className}>{children}</div>;
}

export type LandingGlassBadgeProps = {
    className?: string;
    children: ReactNode;
};

export function LandingGlassBadge({ children, className = '' }: LandingGlassBadgeProps) {
    const glass = useGlass();
    if (glass) {
        const GlassBadge = glass.GlassBadge;
        return <GlassBadge className={className}>{children}</GlassBadge>;
    }
    return (
        <span
            className={`pointer-events-none inline-flex h-[22px] items-center justify-center overflow-hidden rounded-full text-xs leading-none font-semibold tracking-[-0.01em] ${className}`}
        >
            {children}
        </span>
    );
}

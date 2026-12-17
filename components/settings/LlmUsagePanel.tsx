'use client';

import type { LlmUsage, LlmUsageLeg } from '@/lib/actions/llm-settings.actions';
import { formatNumber, formatPercent, formatUserDateTime } from '@/lib/format';
import { useLocale, useT } from '@/lib/i18n/client';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';

/** Español por defecto (tests y llamadas sin hook). */
const esT: TranslateFn = createTranslator('es');

const DATE_TIME_OPTS: Intl.DateTimeFormatOptions = {
    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
};

/** Claves literales: el chequeo de huérfanas de check-i18n no ve plantillas. */
const STATE_KEYS = {
    ok: 'settings.llm.usage.state.ok',
    limited: 'settings.llm.usage.state.limited',
    off: 'settings.llm.usage.state.off',
} as const;

function percent(value: unknown): number | null {
    // Negativo no es consumo: pintarlo daba «-5 %» y width:-5% (inválido,
    // la barra quedaba a ancho completo como si estuviera agotada).
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? Math.round(value) : null;
}

export function LegCard({ leg, t = esT, locale = 'es' as const }: {
    leg: LlmUsageLeg;
    t?: TranslateFn;
    locale?: 'es' | 'en';
}) {
    // Cualquier ventana al 100 % (o rate-limited) limita igual, diga lo que
    // diga `state`: con la mensual agotada y la semanal libre el panel decía
    // «Operativo» (2026-12-14). Defensa en cliente además del backend.
    const quotaExhausted = [leg.quota?.rolling, leg.quota?.weekly, leg.quota?.monthly].some(
        (window) => window?.status === 'rate-limited'
            || (typeof window?.percent === 'number' && window.percent >= 100),
    );
    const stateKey = !leg.active ? 'off' : quotaExhausted ? 'limited' : leg.state;
    const stateClass =
        stateKey === 'ok' ? 'bg-emerald-900/50 appearance-light:bg-accent text-emerald-300 appearance-light:text-ink-emphasis' :
        stateKey === 'limited' ? 'bg-gray-700/50 appearance-light:bg-surface-2 text-ink-secondary' :
        'bg-surface-2 text-ink-secondary';
    // SIEMPRE formatUserDateTime (zona fija Europe/Madrid): formatDate sin
    // timeZone formatea en la zona del PROCESO (UTC en el servidor, Madrid en
    // el navegador), el texto SSR no casa con el del cliente y React rompe la
    // hidratación (#418 en cada carga de /settings; medido en prod 8-nov-2026).
    const weekly = leg.quota?.weekly;
    const monthly = leg.quota?.monthly;
    const weeklyPercent = percent(weekly?.percent);
    const monthlyPercent = percent(monthly?.percent);
    // «Limitado hasta»: la fecha del backend o, si falta, la renovación más
    // tardía de las ventanas agotadas (la mensual manda sobre la semanal).
    const exhaustedResets = [leg.quota?.rolling, weekly, monthly]
        .filter((window) => window?.status === 'rate-limited'
            || (typeof window?.percent === 'number' && window.percent >= 100))
        .map((window) => window?.resetsAt)
        .filter((value): value is string => typeof value === 'string')
        .sort();
    const untilRaw = leg.limited_until ?? exhaustedResets.at(-1) ?? null;
    const until = untilRaw
        ? formatUserDateTime(untilRaw, DATE_TIME_OPTS, undefined, locale)
        : null;
    const resetsAt = typeof weekly?.resetsAt === 'string'
        ? formatUserDateTime(weekly.resetsAt, DATE_TIME_OPTS, undefined, locale)
        : null;
    const monthlyResetsAt = typeof monthly?.resetsAt === 'string'
        ? formatUserDateTime(monthly.resetsAt, DATE_TIME_OPTS, undefined, locale)
        : null;
    const limits = leg.published_limits
        ? Object.values(leg.published_limits).map((l) => l.rpd).filter((v): v is number => typeof v === 'number')
        : [];
    // Topes por modelo con el contador propio de CADA modelo: el máximo
    // (500/día) ocultaba el tope del segundo modelo (20/día) y el contador
    // sumado no era comparable con ninguno de los dos.
    const perModelLimits = leg.published_limits && leg.today_by_model
        ? Object.entries(leg.published_limits)
            .filter(([, limit]) => typeof limit.rpd === 'number')
            .map(([model, limit]) => ({
                model,
                rpd: limit.rpd as number,
                calls: leg.today_by_model?.[model]?.calls ?? 0,
            }))
        : [];

    return (
        <div className="rounded-lg border border-surface-2 appearance-light:border-border bg-surface-0/40 p-4" data-testid={`llm-usage-${leg.id}`}>
            <div className="flex flex-wrap items-center gap-2">
                <span className="text-base font-semibold text-ink-heading">{leg.label}</span>
                <span className={`rounded px-2 py-0.5 text-base ${stateClass}`}>
                    {t(STATE_KEYS[stateKey])}
                    {stateKey === 'limited' && until ? ` · ${t('settings.llm.usage.limitedUntil', { date: until })}` : ''}
                </span>
                <span className="rounded bg-surface-2 px-2 py-0.5 text-base text-ink-secondary">
                    {leg.estimated ? t('settings.llm.usage.estimated') : t('settings.llm.usage.providerData')}
                </span>
            </div>
            {leg.model ? <p className="mt-1 break-all text-base text-ink-secondary">{leg.model}</p> : null}
            {leg.active && weeklyPercent !== null ? (
                <div className="mt-3">
                    <div className="flex justify-between text-base text-ink-secondary">
                        <span>{t('settings.llm.usage.weekly')}</span>
                        <span>{formatPercent(weeklyPercent, { fromRatio: false, digits: 0 }, undefined, locale)}{resetsAt ? ` · ${t('settings.llm.usage.resetsAt', { date: resetsAt })}` : ''}</span>
                    </div>
                    <div className="mt-1 h-2 rounded bg-surface-2">
                        <div className="h-2 rounded bg-sky-500 appearance-light:bg-sky-700" style={{ width: `${Math.min(100, weeklyPercent)}%` }} />
                    </div>
                </div>
            ) : null}
            {leg.active && monthlyPercent !== null ? (
                <div className="mt-2">
                    <div className="flex justify-between text-base text-ink-secondary">
                        <span>{t('settings.llm.usage.monthly')}</span>
                        <span>{formatPercent(monthlyPercent, { fromRatio: false, digits: 0 }, undefined, locale)}{monthlyResetsAt ? ` · ${t('settings.llm.usage.resetsAt', { date: monthlyResetsAt })}` : ''}</span>
                    </div>
                    <div className="mt-1 h-2 rounded bg-surface-2">
                        <div className="h-2 rounded bg-indigo-500 appearance-light:bg-indigo-700" style={{ width: `${Math.min(100, monthlyPercent)}%` }} />
                    </div>
                </div>
            ) : null}
            {leg.active && leg.today ? (
                <p className="mt-2 text-base text-ink-secondary">
                    {t('settings.llm.usage.today', { calls: formatNumber(leg.today.calls, { maximumFractionDigits: 0 }, undefined, locale), tokens: formatNumber(leg.today.tokens, { maximumFractionDigits: 0 }, undefined, locale) })}
                </p>
            ) : null}
            {leg.active && perModelLimits.length > 0 ? (
                <>
                    {perModelLimits.map(({ model, rpd, calls }) => (
                        <p key={model} className="mt-1 text-base text-ink-secondary">
                            {t('settings.llm.usage.publishedLimitsPerModel', {
                                model,
                                calls: formatNumber(calls, { maximumFractionDigits: 0 }, undefined, locale),
                                rpd: formatNumber(rpd, { maximumFractionDigits: 0 }, undefined, locale),
                            })}
                        </p>
                    ))}
                    <p className="mt-1 text-base text-ink-secondary">
                        {t('settings.llm.usage.publishedLimitsSharedNote')}
                    </p>
                </>
            ) : leg.active && limits.length > 0 ? (
                <p className="mt-1 text-base text-ink-secondary">
                    {t('settings.llm.usage.publishedLimits', { rpd: formatNumber(Math.max(...limits), { maximumFractionDigits: 0 }, undefined, locale) })}
                </p>
            ) : null}
        </div>
    );
}

export default function LlmUsagePanel({ usage }: { usage: LlmUsage }) {
    const t = useT();
    const locale = useLocale();
    if (usage.source === 'tenant') {
        return <p className="text-base text-ink-secondary">{t('settings.llm.usage.tenant')}</p>;
    }
    // Gemini único: el backend solo devuelve la pata Gemini; el subtítulo
    // de cadena (Go → free → Gemini) ya no describe quién responde.
    const geminiOnly = usage.legs.length === 1 && usage.legs[0]?.id === 'gemini';
    return (
        <div className="flex flex-col gap-3">
            <p className="text-base text-ink-secondary">
                {geminiOnly ? t('settings.llm.usage.subtitleGeminiOnly') : t('settings.llm.usage.subtitle')}
            </p>
            {usage.legs.map((leg) => (
                <LegCard key={leg.id} leg={leg} t={t} locale={locale} />
            ))}
            <p className="text-base text-ink-secondary">
                {t('settings.llm.usage.generatedAt', {
                    date: formatUserDateTime(usage.generated_at, DATE_TIME_OPTS, undefined, locale),
                })}
            </p>
        </div>
    );
}

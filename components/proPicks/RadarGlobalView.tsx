'use client';

import { useRef, useState } from 'react';
import { AlertTriangle, ExternalLink, Loader2, Radar } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { InfoTip } from '@/components/ui/info-tip';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { getRadarCandidates, type RadarCandidate, type RadarResult } from '@/lib/actions/propicks-radar.actions';

const REGION_PRESETS = [
    { id: 'global', label: 'propicks.radar.regionGlobal' as const, regions: [] },
    { id: 'europa', label: 'propicks.radar.regionEurope' as const, regions: ['es', 'de', 'fr', 'gb', 'it', 'nl', 'se', 'ch'] },
    { id: 'asia', label: 'propicks.radar.regionAsia' as const, regions: ['hk', 'jp'] },
    { id: 'us', label: 'propicks.radar.regionUs' as const, regions: ['us'] },
];

/** Presupuesto de la búsqueda de candidatos: la acción usa la lectura
    rápida del backend (~17 s en el peor caso: 8 s + reintento de 8 s). */
const RADAR_LOAD_TIMEOUT_MS = 30_000;

function YieldValue({ candidate }: { candidate: RadarCandidate }) {
    const t = useT();
    const { formatPercent } = useFormat();
    if (candidate.dividend_yield === null) {
        return <span className="text-sm text-gray-500">{t('propicks.radar.na')}</span>;
    }
    return <span className="text-sm text-gray-200">{formatPercent(candidate.dividend_yield)}</span>;
}

export default function RadarGlobalView() {
    const t = useT();
    const locale = useLocale();
    const { formatNumber } = useFormat();
    const [preset, setPreset] = useState('global');
    const [result, setResult] = useState<RadarResult | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const requestId = useRef(0);
    const changePreset = (next: string) => {
        if (next === preset) return;
        requestId.current += 1;
        setPreset(next);
        setResult(null);
        setError(null);
        setLoading(false);
    };

    const buscar = async () => {
        const request = ++requestId.current;
        setLoading(true);
        setResult(null);
        setError(null);
        let timer: ReturnType<typeof setTimeout> | undefined;
        try {
            const active = REGION_PRESETS.find((p) => p.id === preset) ?? REGION_PRESETS[0];
            // Sin presupuesto propio, una acción colgada deja «Buscar
            // candidatos» deshabilitado para siempre: en vivo (2026-12-11)
            // el radar falló a los ~12 s con error declarado, pero si la
            // acción se atasca en la cola de Next no hay error ni reintento
            // posible. 30 s cubre el camino feliz y acota el atasco; el
            // botón «Reintentar» vuelve a pedir los datos (nueva petición).
            const timeout = new Promise<null>((resolve) => {
                timer = setTimeout(() => resolve(null), RADAR_LOAD_TIMEOUT_MS);
            });
            const data = await Promise.race([getRadarCandidates(active.regions), timeout]);
            if (request !== requestId.current) return;
            if (data === null) {
                setError(t('propicks.radar.timeout'));
                return;
            }
            setResult(data);
        } catch {
            // Sin candidatos inventados ni cacheados: error honesto.
            if (request === requestId.current) setError(t('propicks.radar.unavailable'));
        } finally {
            clearTimeout(timer);
            if (request === requestId.current) setLoading(false);
        }
    };

    return (
        <div className="space-y-4">
            <p className="text-xs text-gray-500">
                {t('propicks.radar.unverified')}
            </p>
            <div className="flex flex-wrap items-center gap-2">
                {REGION_PRESETS.map((p) => (
                    <Button
                        key={p.id}
                        size="sm"
                        variant={preset === p.id ? 'default' : 'outline'}
                        aria-pressed={preset === p.id}
                        onClick={() => changePreset(p.id)}
                        className="min-h-[44px]"
                    >
                        {t(p.label)}
                    </Button>
                ))}
                <Button onClick={buscar} disabled={loading} className="min-h-[44px]">
                    {loading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Radar className="mr-2 h-4 w-4" />}
                    {t('propicks.radar.search')}
                </Button>
            </div>
            <span className="inline-flex"><InfoTip label={t('propicks.radar.search')}><p>{t('propicks.radar.liveNote')}</p></InfoTip></span>
            {!result && !loading && !error && (
                <p className="text-sm text-gray-400" role="status">{t('propicks.radar.idleHint')}</p>
            )}
            {loading && (
                <p className="flex items-center gap-2 text-sm text-gray-300" role="status" aria-busy="true">
                    <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-teal-400" />
                    {t('propicks.radar.liveNote')}
                </p>
            )}
            {error && (
                <Card className="border-amber-800 bg-amber-950/40 p-4">
                    <p className="text-sm text-amber-200" role="alert">{error}</p>
                    <Button onClick={buscar} disabled={loading} className="mt-3 min-h-[44px]" variant="outline">
                        {t('common.actions.retry')}
                    </Button>
                </Card>
            )}
            {result && (
                <>
                    <p className="text-xs text-gray-500">
                        {t('propicks.radar.generated', { date: new Date(result.generado_en).toLocaleString(locale === 'en' ? 'en-US' : 'es-ES'), regions: result.regiones.join(', ') || 'global' })}
                    </p>
                    {result.candidatos.length === 0 ? (
                        <div className="space-y-1">
                            <p className="text-sm text-gray-400">{t('propicks.radar.empty')}</p>
                            {/* Vivo A12: no hay otro filtro que cambiar salvo
                                la region; culpar a «estos filtros» engana.
                                Y un 0 candidatos no es un error: el error
                                tiene su propia tarjeta (ver arriba). */}
                            <p className="text-xs text-gray-500">{t('propicks.radar.emptyHint')}</p>
                        </div>
                    ) : (
                        <div className="grid gap-3 sm:grid-cols-2">
                            {result.candidatos.map((c) => (
                                <Card key={c.symbol} className="border-gray-700 bg-gray-800/60 p-4">
                                    <div className="flex items-start justify-between gap-2">
                                        <div>
                                            <span className="font-semibold text-teal-300">{c.symbol}</span>{' '}
                                            <span className="text-sm text-gray-300">{c.name ?? ''}</span>
                                            <p className="text-xs text-gray-500">
                                                {[c.exchange, c.currency].filter(Boolean).join(' · ')}
                                            </p>
                                        </div>
                                        {c.en_universo_propio && (
                                            <span className="rounded bg-teal-900 px-2 py-0.5 text-xs text-teal-300">
                                            {t('propicks.radar.inUniverse')}
                                        </span>
                                        )}
                                    </div>
                                    <div className="mt-3 grid grid-cols-2 gap-2">
                                        <div>
                                            <p className="text-xs text-gray-500">P/B</p>
                                            <p className="text-sm text-gray-200">
                                                {c.price_to_book === null
                                                    ? t('propicks.radar.na')
                                            : `${formatNumber(c.price_to_book, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}x`}
                                            </p>
                                        </div>
                                        <div>
                                            <p className="text-xs text-gray-500">{t('propicks.radar.dividend')}</p>
                                            <YieldValue candidate={c} />
                                        </div>
                                    </div>
                                    {c.yield_extremo_revisar && (
                                        <p className="mt-2 flex items-center gap-1 text-xs text-amber-400">
                                            <AlertTriangle className="h-3 w-3" /> {t('propicks.radar.yieldExtreme')}
                                        </p>
                                    )}
                                    {c.via_cotejo && (
                                        <a
                                            href={c.via_cotejo}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="mt-2 inline-flex min-h-[44px] items-center gap-1 text-xs text-teal-400 underline"
                                        >
                                            {t('propicks.radar.checkHkex')} <ExternalLink className="h-3 w-3" />
                                        </a>
                                    )}
                                </Card>
                            ))}
                        </div>
                    )}
                </>
            )}
        </div>
    );
}

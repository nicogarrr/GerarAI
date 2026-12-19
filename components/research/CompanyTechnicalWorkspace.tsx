'use client';

import { useEffect, useState, type ComponentType } from 'react';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { useT } from '@/lib/i18n/client';
import ChartLoadRecovery from './ChartLoadRecovery';
import { CHART_LOAD_LIMIT_MS, loadTechnicalChart } from './technical-chart-chunks';

type ChartProps = { snapshot: CompanyMarketSnapshot; defaultRange?: '1D' | '5D' | '1M' | '1A'; defaultChartType?: 'line' | 'candles'; headerQuote?: ExtendedQuote | null };
type ChartState = { kind: 'loading' | 'failed' } | { kind: 'ready'; Chart: ComponentType<ChartProps> };

export function CompanyTechnicalWorkspace(props: ChartProps) {
    const t = useT();
    const [state, setState] = useState<ChartState>({ kind: 'loading' });
    useEffect(() => {
        let mounted = true;
        // Pasado el límite se ofrece recargar, pero una importación lenta
        // que llega después SÍ se pinta: descartarla dejaba la primera
        // visita con el gráfico vacío hasta recargar a mano, aunque el
        // módulo ya estuviera en el navegador.
        const timer = setTimeout(() => {
            setState((current) => (current.kind === 'loading' ? { kind: 'failed' } : current));
        }, CHART_LOAD_LIMIT_MS);
        void loadTechnicalChart().then(
            ({ default: Chart }) => { if (mounted) { clearTimeout(timer); setState({ kind: 'ready', Chart }); } },
            () => { if (mounted) { clearTimeout(timer); setState({ kind: 'failed' }); } },
        );
        return () => { mounted = false; clearTimeout(timer); };
    }, []);
    if (state.kind === 'ready') return <state.Chart {...props} />;
    // Reserva con la geometría final del gráfico, no una caja genérica:
    // lienzo 340/440/520px + cabecera de precio + conmutador línea/velas
    // + lectura OHLC + fila de rangos (dos filas en móvil) suman
    // ~640/704/784px. Con 400px todo lo de debajo saltaba >200px al
    // llegar el chunk en la primera visita (CLS en la ficha).
    const frame = 'h-[40rem] rounded-xl border border-gray-800 bg-surface-1 sm:h-[44rem] xl:h-[49rem]';
    if (state.kind === 'failed') return <div className={frame}><ChartLoadRecovery /></div>;
    return (
        <div className={`${frame} flex flex-col justify-end gap-3 p-4`} role="status" aria-label={t('research.chart.loadingAria')}>
            <p className="text-sm text-gray-400">{t('research.chart.loadingAria')}</p>
            <div aria-hidden="true" className="flex h-56 animate-pulse items-end gap-2">
                {[35, 55, 45, 70, 60, 85, 75, 95].map((h, i) => <div className="flex-1 rounded-t bg-gray-800" key={i} style={{ height: `${h}%` }} />)}
            </div>
            <div aria-hidden="true" className="h-3 w-full animate-pulse rounded bg-gray-800" />
        </div>
    );
}

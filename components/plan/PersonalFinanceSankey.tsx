import { useFormat, useT } from '@/lib/i18n/client';
import type { SankeyFlow } from '@/lib/plan/personal-finance';

const FLOW_CLASSES: Record<string, { bar: string; ribbon: string }> = {
    essential: { bar: 'fill-rose-400 bg-rose-400', ribbon: 'fill-rose-400' },
    nonessential: { bar: 'fill-amber-400 bg-amber-400', ribbon: 'fill-amber-400' },
    cushion: { bar: 'fill-teal-400 bg-teal-400', ribbon: 'fill-teal-400' },
    contributions: { bar: 'fill-sky-400 bg-sky-400', ribbon: 'fill-sky-400' },
    remainder: { bar: 'fill-gray-400 bg-gray-400', ribbon: 'fill-gray-400' },
    other: { bar: 'fill-violet-400 bg-violet-400', ribbon: 'fill-violet-400' },
};
const FALLBACK = { bar: 'fill-violet-400 bg-violet-400', ribbon: 'fill-violet-400' };

/**
 * Sankey ingresos → destinos. En escritorio, cintas SVG; en móvil (360–390 px)
 * barras verticales compactas sin scroll horizontal. La tabla equivalente va
 * siempre debajo: es la vía de lector de pantalla y teclado, así que el
 * gráfico es decorativo (aria-hidden) y no duplica la lectura.
 */
export function PersonalFinanceSankey({
    income,
    withdrawals = 0,
    deficit = 0,
    flows,
    currency,
}: {
    income: number | null;
    /** Retiradas netas del bróker: segunda fuente cuando superan a las aportaciones. */
    withdrawals?: number;
    /** Déficit calculado con los movimientos del periodo, sin origen identificado. */
    deficit?: number;
    flows: SankeyFlow[];
    currency: string;
}) {
    const t = useT();
    const f = useFormat();
    const flowLabels = {
        essential: 'plan.personalFinance.flows.essential',
        nonessential: 'plan.personalFinance.flows.nonessential',
        cushion: 'plan.personalFinance.flows.cushion',
        contributions: 'plan.personalFinance.flows.contributions',
        remainder: 'plan.personalFinance.flows.remainder',
        other: 'plan.personalFinance.flows.other',
    } as const;
    const label = (flow: SankeyFlow) =>
        flow.id in flowLabels
            ? t(flowLabels[flow.id as keyof typeof flowLabels])
            : flow.label;
    const source = (income ?? 0) + withdrawals + deficit;
    const share = (value: number) => (source > 0 ? value / source : 0);

    if (flows.length === 0 || income === null || source <= 0) {
        return <p className="text-sm text-gray-400">{t('plan.personalFinance.flows.empty')}</p>;
    }

    const total = flows.reduce((sum, flow) => sum + flow.value, 0);
    const width = 640;
    const rowH = 44;
    const height = Math.max(160, flows.length * rowH + 16);
    const leftX = 150;
    const rightX = 470;
    const barW = 14;
    const usable = height - 32;
    const scale = usable / Math.max(total, source);
    const incomeH = Math.max(8, source * scale);
    const ribbons = flows.reduce<{ flow: SankeyFlow; h: number; y0: number; y1: number }[]>(
        (acc, flow) => {
            const h = Math.max(3, flow.value * scale);
            const prev = acc[acc.length - 1];
            const y0 = prev ? prev.y0 + prev.h + 2 : 16;
            const y1 = prev ? prev.y1 + Math.max(prev.h, 28) + 8 : 16;
            return [...acc, { flow, h, y0, y1 }];
        },
        [],
    );
    const lastRibbon = ribbons[ribbons.length - 1];
    const svgHeight = Math.max(height, (lastRibbon ? lastRibbon.y1 + Math.max(lastRibbon.h, 28) : 16) + 8);

    return (
        <div className="min-w-0">
            {/* Escritorio: Sankey de cintas */}
            <svg
                aria-hidden="true"
                focusable="false"
                viewBox={`0 0 ${width} ${svgHeight}`}
                className="hidden h-auto w-full sm:block"
                role="presentation"
            >
                <rect x={leftX} y={16} width={barW} height={incomeH} rx={3} className="fill-teal-300" />
                <text x={leftX - 10} y={32} textAnchor="end" className="fill-gray-200 text-sm font-semibold">
                    {t('plan.personalFinance.flows.income')}
                </text>
                <text x={leftX - 10} y={52} textAnchor="end" className="fill-gray-400 text-xs tabular-nums">
                    {f.formatMoney(income, currency)}
                </text>
                {ribbons.map(({ flow, h, y0, y1 }) => {
                    const classes = FLOW_CLASSES[flow.id] ?? FALLBACK;
                    const midX = (leftX + barW + rightX) / 2;
                    return (
                        <g key={flow.id}>
                            <path
                                d={`M ${leftX + barW} ${y0} C ${midX} ${y0}, ${midX} ${y1}, ${rightX} ${y1} L ${rightX} ${y1 + h} C ${midX} ${y1 + h}, ${midX} ${y0 + h}, ${leftX + barW} ${y0 + h} Z`}
                                className={classes.ribbon}
                                fillOpacity={0.35}
                            />
                            <rect x={rightX} y={y1} width={barW} height={h} rx={3} className={classes.bar} />
                            <text x={rightX + barW + 10} y={y1 + 14} className="fill-gray-200 text-sm">
                                {label(flow)}
                            </text>
                            <text x={rightX + barW + 10} y={y1 + 32} className="fill-gray-400 text-xs tabular-nums">
                                {f.formatMoney(flow.value, currency)} · {f.formatPercent(share(flow.value))}
                            </text>
                        </g>
                    );
                })}
            </svg>

            {/* Móvil: barras verticales, sin scroll horizontal */}
            <ul aria-hidden="true" className="grid gap-3 sm:hidden">
                {flows.map((flow) => {
                    const classes = FLOW_CLASSES[flow.id] ?? FALLBACK;
                    return (
                        <li key={flow.id} className="min-w-0">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                                <span className="font-medium text-gray-200">{label(flow)}</span>
                                <span className="tabular-nums text-gray-400">
                                    {f.formatMoney(flow.value, currency)} · {f.formatPercent(share(flow.value))}
                                </span>
                            </div>
                            <div className="mt-1 h-2.5 overflow-hidden rounded-full bg-gray-800">
                                <div
                                    className={`h-full rounded-full ${classes.bar.split(' ')[1]}`}
                                    style={{ width: `${Math.min(100, Math.max(2, share(flow.value) * 100))}%` }}
                                />
                            </div>
                        </li>
                    );
                })}
            </ul>

            {/* Tabla equivalente accesible */}
            <div className="mt-4 min-w-0">
                <table className="w-full text-sm">
                    <caption className="sr-only">{t('plan.personalFinance.flows.tableCaption')}</caption>
                    <thead>
                        <tr className="border-b border-gray-800 text-left text-gray-400">
                            <th scope="col" className="py-2 pr-2 font-medium">{t('plan.personalFinance.flows.destination')}</th>
                            <th scope="col" className="py-2 pr-2 text-right font-medium">{t('plan.personalFinance.flows.amount')}</th>
                            <th scope="col" className="py-2 text-right font-medium">{t('plan.personalFinance.flows.share')}</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr className="border-b border-gray-800/60 font-medium text-gray-100">
                            <th scope="row" className="py-2 pr-2 text-left font-medium">{t('plan.personalFinance.flows.income')}</th>
                            <td className="py-2 pr-2 text-right tabular-nums">{f.formatMoney(income, currency)}</td>
                            <td className="py-2 text-right tabular-nums">{f.formatPercent(share(income))}</td>
                        </tr>
                        {withdrawals > 0 ? (
                            <tr className="border-b border-gray-800/60 font-medium text-gray-100">
                                <th scope="row" className="py-2 pr-2 text-left font-medium">{t('plan.personalFinance.flows.withdrawals')}</th>
                                <td className="py-2 pr-2 text-right tabular-nums">{f.formatMoney(withdrawals, currency)}</td>
                                <td className="py-2 text-right tabular-nums">{f.formatPercent(share(withdrawals))}</td>
                            </tr>
                        ) : null}
                        {deficit > 0 ? (
                            <tr className="border-b border-gray-800/60 font-medium text-gray-100">
                                <th scope="row" className="py-2 pr-2 text-left font-medium">{t('plan.personalFinance.flows.deficit')}</th>
                                <td className="py-2 pr-2 text-right tabular-nums">{f.formatMoney(deficit, currency)}</td>
                                <td className="py-2 text-right tabular-nums">{f.formatPercent(share(deficit))}</td>
                            </tr>
                        ) : null}
                        {flows.map((flow) => (
                            <tr key={flow.id} className="border-b border-gray-800/60 text-gray-200">
                                <th scope="row" className="py-2 pr-2 text-left font-normal">{label(flow)}</th>
                                <td className="py-2 pr-2 text-right tabular-nums">{f.formatMoney(flow.value, currency)}</td>
                                <td className="py-2 text-right tabular-nums">{f.formatPercent(share(flow.value))}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </div>
    );
}

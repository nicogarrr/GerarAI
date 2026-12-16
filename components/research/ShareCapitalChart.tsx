'use client';

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { ShareCapital } from '@/lib/actions/share-capital.actions';
import { useChartColors } from '@/lib/charts/chart-colors';
import { useFormat, useT } from '@/lib/i18n/client';

/**
 * Gráfica de evolución de acciones (recharts, ~120 KB gzip con sus d3).
 * Vive en su propio chunk y se carga diferida desde ShareCapitalPanel:
 * la tabla de saldos -el dato- pinta al instante y la librería de gráficas
 * no viaja en el bundle inicial de /research/[ticker]/share-capital.
 */
export default function ShareCapitalChart({ series }: { series: ShareCapital['series'] }) {
  const { formatCompact: compact, formatMarketDate } = useFormat();
  const chartColors = useChartColors();
  const t = useT();
  return (
    <ResponsiveContainer width="100%" height="100%">{/* accessibilityLayer=false: el SVG focable de Recharts 3 seria un stop de Tab sin nombre; el dato ya esta en la tabla de saldos del panel. */}<LineChart data={series} margin={{ left: 8, right: 16, top: 10, bottom: 10 }} accessibilityLayer={false}>
      <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" /><XAxis dataKey="date" tickFormatter={(value) => formatMarketDate(String(value), { month: 'short', year: '2-digit' })} tick={{ fontSize: 10, fill: chartColors.axis }} minTickGap={32} />
      <YAxis tickFormatter={(value) => compact(Number(value))} tick={{ fontSize: 10, fill: chartColors.axis }} width={65} domain={['auto', 'auto']} />
      <Tooltip formatter={(value) => [compact(Number(value)), t('research.shareCapital.shares')]} labelFormatter={(value) => formatMarketDate(String(value))} contentStyle={{ background: chartColors.tooltipBg, border: `1px solid ${chartColors.grid}`, color: chartColors.tooltipInk }} />
      <Line type="linear" dataKey="value" stroke={chartColors.series1} dot={false} strokeWidth={2} isAnimationActive={false} />
    </LineChart></ResponsiveContainer>
  );
}

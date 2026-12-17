import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SenalesSection } from '@/components/cripto/SenalesSection';
import { createTranslator } from '@/lib/i18n/translate';
import type { CriptoSenalItem } from '@/lib/actions/cripto.actions';

const kinds = ['rsi_sobreventa', 'rsi_sobrecompra', 'volumen_anomalo', 'funding_extremo', 'oi_salto', 'NEW_BACKEND_ID', '__proto__'];
const signals: CriptoSenalItem[] = kinds.map((tipo, index) => ({
    simbolo: `EX${index}`, tipo, estado: index === 1 ? 'desfasado' : 'vigente', valor: '2', umbral: '1',
    fuente: 'Kraken', ts_dato_utc: '2026-12-10T14:00:00', leido_utc: '2026-12-10T14:00:05',
}));

describe('etiquetas del escáner cripto', () => {
    it.each([
        ['es', ['RSI en sobreventa', 'RSI en sobrecompra', 'Volumen inusual', 'Tasa de financiación extrema', 'Cambio brusco del interés abierto', 'Tipo de señal no reconocido', 'Tipo de señal no reconocido']],
        ['en', ['Oversold RSI', 'Overbought RSI', 'Unusual volume', 'Extreme funding rate', 'Sharp change in open interest', 'Unrecognized signal type', 'Unrecognized signal type']],
    ] as const)('traduce cada tipo y oculta identificadores desconocidos (%s)', (locale, names) => {
        render(<SenalesSection data={{ senales: signals }} ti={createTranslator(locale)} fmt={{ dateTime: (value) => value, number: (value) => value }} />);
        const rows = screen.getAllByRole('listitem');
        expect(rows).toHaveLength(signals.length);
        names.forEach((label, index) => {
            expect(within(rows[index]).getByText(`EX${index}: ${label}`)).toBeVisible();
            expect(rows[index]).not.toHaveTextContent(kinds[index]);
        });
        expect(within(rows[1]).queryByText('2')).toBeNull();
    });
});

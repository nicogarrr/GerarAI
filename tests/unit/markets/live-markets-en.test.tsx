import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: async () => null }));

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import { formatQuoteAge, formatQuoteChangePercent, localizeInstrumentType, type LiveMarketsResult } from '@/lib/market/live-quotes';

const PANEL_DATA: LiveMarketsResult = {
    fetchedAt: 1_762_000_000_000,
    groups: [
        {
            key: 'indice',
            quotes: [
                {
                    symbol: '^GSPC',
                    nameKey: 'gspc',
                    kind: 'indice',
                    unit: 'index',
                    decimals: 2,
                    price: 6000.12,
                    change: 10.5,
                    changePercent: 0.18,
                    changeReferenceDate: '2025-10-30',
                    timestamp: 1_762_000_000,
                    currency: 'USD',
                    session: 'regular',
                    exchangeName: null,
                    instrumentType: null,
                },
            ],
        },
    ],
};

describe('Mercados en directo en inglés', () => {
    it('panel en inglés', () => {
        render(<LocaleProvider locale="en"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        expect(screen.getAllByText('Quote provider unavailable. Retrying every 30 seconds.')[0]).toBeTruthy();
        expect(screen.getByRole('tab', { name: 'Commodities' })).toBeTruthy();
        expect(screen.getByRole('button', { name: 'Refresh now' })).toBeTruthy();
    });

    it('en español no cambia', () => {
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={null} /></LocaleProvider>);
        expect(screen.getAllByText('Proveedor de cotizaciones no disponible. Se reintenta cada 30 segundos.')[0]).toBeTruthy();
        expect(screen.getByRole('tab', { name: 'Materias primas' })).toBeTruthy();
    });

    it('la tabla tiene nombre y cabeceras de columna accesibles', () => {
        render(<LocaleProvider locale="en"><LiveMarketsPanel initial={PANEL_DATA} /></LocaleProvider>);
        expect(screen.getByRole('table', { name: 'Quotes: Indices' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Instrument' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Price' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Change' })).toBeTruthy();
    });

    it('cabeceras accesibles en español', () => {
        render(<LocaleProvider locale="es"><LiveMarketsPanel initial={PANEL_DATA} /></LocaleProvider>);
        expect(screen.getByRole('table', { name: 'Cotizaciones: Índices' })).toBeTruthy();
        expect(screen.getByRole('columnheader', { name: 'Instrumento' })).toBeTruthy();
    });

    it.each([
        { locale: 'es', label: 'Cotizaciones: Índices', base: 'vs cierre 30/10/2025', hint: 'Desliza para ver más columnas' },
        { locale: 'en', label: 'Quotes: Indices', base: 'vs 30/10/2025 close', hint: 'Scroll to see more columns' },
    ] as const)('permite alcanzar la última columna y solo anuncia si queda contenido ($locale)', ({ locale, label, base, hint }) => {
        render(<LocaleProvider locale={locale}><LiveMarketsPanel initial={PANEL_DATA} /></LocaleProvider>);
        const region = screen.getByRole('region', { name: label });
        expect(within(region).getByRole('table', { name: label })).toBeVisible();
        expect(within(region).getByText(base)).toBeVisible();
        expect(region).toHaveAttribute('tabindex', '0');
        region.focus();
        expect(region).toHaveFocus();
        expect(region).not.toHaveAttribute('aria-describedby');

        // jsdom no calcula el ancho. Emula el recorrido de una tabla más ancha que la pantalla.
        Object.defineProperties(region, { clientWidth: { value: 288 }, scrollWidth: { value: 368 } });
        fireEvent.scroll(region, { target: { scrollLeft: 1 } });
        expect(region).toHaveAccessibleDescription(hint);
        fireEvent.scroll(region, { target: { scrollLeft: 80 } });
        expect(region).not.toHaveAttribute('aria-describedby');

        const search = screen.getByRole('searchbox');
        fireEvent.change(search, { target: { value: 'sinCoincidencias123' } });
        expect(screen.queryByRole('region', { name: label })).toBeNull();
        fireEvent.change(search, { target: { value: '^GSPC' } });
        expect(screen.getByRole('region', { name: label })).toBeInTheDocument();
    });

    it('edad, cambio y tipo según idioma', () => {
        expect(formatQuoteAge(125)).toBe('hace ~2 min');
        expect(formatQuoteAge(125, 'en')).toBe('~2 min ago');
        expect(formatQuoteAge(3900, 'en')).toBe('1 h 5 min ago');
        expect(formatQuoteChangePercent(1.5, 'en')).toBe('+1.50');
        expect(formatQuoteChangePercent(1.5)).toBe('+1,50');
        expect(localizeInstrumentType('EQUITY', 'en')).toBe('stock');
        expect(localizeInstrumentType('EQUITY')).toBe('acción');
    });
});

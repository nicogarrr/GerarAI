import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import TechnicalSignalsCard from '@/components/research/TechnicalSignalsCard';
import { LocaleProvider } from '@/lib/i18n/client';
import type { TechnicalBar } from '@/lib/market/technical';

function bars(count: number, fn: (i: number) => number): TechnicalBar[] {
    const dates: string[] = [];
    const cursor = new Date(Date.UTC(2026, 10, 27));
    while (dates.length < count) {
        if (cursor.getUTCDay() !== 0 && cursor.getUTCDay() !== 6) dates.unshift(cursor.toISOString().slice(0, 10));
        cursor.setUTCDate(cursor.getUTCDate() - 1);
    }
    const closes = Array.from({ length: count }, (_, i) => fn(i));
    let prev = closes[0];
    return closes.map((close, i) => {
        const open = prev;
        prev = close;
        return { date: dates[i], open, high: Math.max(open, close) + 0.5, low: Math.min(open, close) - 0.5, close, volume: 1000 };
    });
}
const SINE = bars(120, (i) => 50 + 10 * Math.sin(i / 5) + 3 * Math.sin(i));
const TODAY = '2026-11-28';

describe('TechnicalSignalsCard', () => {
    it('español: balance, recuento, señales con fecha y aviso de velas cerradas', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Señales técnicas');
        expect(screen.getByTestId('technical-signals-balance')).toHaveTextContent('Señales equilibradas');
        expect(card).toHaveTextContent('22 alcistas · 22 bajistas');
        expect(card).toHaveTextContent('Últimas 63 sesiones cerradas');
        expect(card).toHaveTextContent('Calculado con velas cerradas hasta');
        expect(card).toHaveTextContent('no una recomendación');
        const items = within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem');
        expect(items).toHaveLength(5);
        // La señal más reciente (RSI alcista, 27-nov-2026) va primero y lleva etiqueta de texto, no solo color.
        expect(items[0]).toHaveTextContent('Alcista');
        expect(items[0]).toHaveTextContent('El RSI sale de sobreventa');
        expect(items[0].querySelector('time')).toHaveAttribute('datetime', '2026-11-27');
    });

    it('inglés: mismo contenido traducido', () => {
        render(<LocaleProvider locale="en"><TechnicalSignalsCard bars={SINE} today={TODAY} /></LocaleProvider>);
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Technical signals');
        expect(card).toHaveTextContent('22 bullish · 22 bearish');
        expect(card).toHaveTextContent('Last 63 closed sessions');
        expect(card).toHaveTextContent('RSI leaves oversold');
        expect(card).not.toHaveTextContent('Alcista');
        expect(screen.getByRole('button', { name: 'Weekly' })).toBeInTheDocument();
    });

    it('semanal: 6 señales (Momentum y Williams %R), ventana en semanas y expansor', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        fireEvent.click(screen.getByRole('button', { name: 'Semanal' }));
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('2 alcistas · 4 bajistas');
        expect(card).toHaveTextContent('Últimas 23 semanas cerradas');
        expect(card).toHaveTextContent('hasta 20 nov 2026');
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(5);
        expect(screen.getByRole('button', { name: 'Semanal' })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByRole('button', { name: 'Ver las 6 señales' })).toBeInTheDocument();
    });

    it('«Ver las 44 señales» despliega y «Ver menos» recoge', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        const more = screen.getByRole('button', { name: 'Ver las 44 señales' });
        expect(more).toHaveAttribute('aria-expanded', 'false');
        expect(more.className).toContain('min-h-11');
        fireEvent.click(more);
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(44);
        fireEvent.click(screen.getByRole('button', { name: 'Ver menos' }));
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(5);
    });

    it('pocas velas: «Sin datos suficientes» con el recuento real, nunca «0 señales»', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 10)} today={TODAY} />);
        expect(screen.getByTestId('technical-signals-nodata')).toHaveTextContent('Sin datos suficientes: se necesitan al menos 15 velas cerradas y hay 10.');
        expect(screen.queryByTestId('technical-signals-balance')).toBeNull();
        expect(screen.getByTestId('technical-signals')).not.toHaveTextContent('0 alcistas');
    });

    it('historial corto: aviso de que el MACD aún no emite', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 30)} today={TODAY} />);
        expect(screen.getByTestId('technical-signals')).toHaveTextContent('Historial corto (30 velas cerradas)');
    });

    it('móvil primero: selector Diario/Semanal con objetivos de 44 px', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        for (const name of ['Diario', 'Semanal']) expect(screen.getByRole('button', { name }).className).toContain('min-h-11');
    });

    it('menos de 15 velas: ni «Historial corto» ni señales, solo «Sin datos suficientes»', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 10)} today={TODAY} />);
        expect(screen.queryByTestId('technical-signals-short')).toBeNull();
        expect(screen.queryByTestId('technical-signals-list')).toBeNull();
        expect(screen.getByTestId('technical-signals-nodata')).toBeInTheDocument();
    });

    it('borde exacto de 5 señales: se ven las 5 y no hay «Ver las N señales»; con 44 sí', () => {
        const down = bars(80, (i) => (i < 25 ? 100 + i : 100 + 25 - (i - 24))); // V invertida (vértice en la vela 25): 5 señales bajistas
        render(<TechnicalSignalsCard bars={down} today={TODAY} />);
        expect(screen.getByTestId('technical-signals')).toHaveTextContent('0 alcistas · 5 bajistas');
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(5);
        expect(screen.queryByRole('button', { name: /Ver las/ })).toBeNull();
    });

    it('cambiar de periodo recoge la lista desplegada (vuelve a 5 al regresar al diario)', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        fireEvent.click(screen.getByRole('button', { name: 'Ver las 44 señales' }));
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(44);
        fireEvent.click(screen.getByRole('button', { name: 'Semanal' }));
        fireEvent.click(screen.getByRole('button', { name: 'Diario' }));
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')).toHaveLength(5);
        expect(screen.getByRole('button', { name: 'Ver las 44 señales' })).toHaveAttribute('aria-expanded', 'false');
    });
});

describe('TechnicalSignalsCard: «hoy» con reloj fijo (límite UTC)', () => {
    afterEach(() => { vi.useRealTimers(); });

    it('27-nov 23:59:59 UTC: la vela del 27 es «hoy» y no emite (observada hasta el 26)', () => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-11-27T23:59:59Z'));
        render(<TechnicalSignalsCard bars={SINE} />);
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Calculado con velas cerradas hasta 26 nov 2026.');
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')[0].querySelector('time')).toHaveAttribute('datetime', '2026-11-26');
    });

    it('28-nov 00:00:00 UTC: la vela del 27 ya está cerrada y emite', () => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-11-28T00:00:00Z'));
        render(<TechnicalSignalsCard bars={SINE} />);
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Calculado con velas cerradas hasta 27 nov 2026.');
        expect(within(screen.getByTestId('technical-signals-list')).getAllByRole('listitem')[0].querySelector('time')).toHaveAttribute('datetime', '2026-11-27');
    });
});

describe('TechnicalSignalsCard: ventana real', () => {
    it('con menos velas que la ventana nominal muestra el número real de velas cerradas', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 40)} today={TODAY} />);
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Últimas 40 sesiones cerradas');
        expect(card).not.toHaveTextContent('63 sesiones');
    });

    it('la vela de hoy no cuenta: 40 velas con hoy = la última → 39 sesiones cerradas', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 40)} today={SINE[39].date} />);
        expect(screen.getByTestId('technical-signals')).toHaveTextContent('Últimas 39 sesiones cerradas');
    });

    it('semanal con menos semanas que 26: número real de semanas cerradas', () => {
        render(<TechnicalSignalsCard bars={SINE.slice(0, 100)} today={TODAY} />);
        fireEvent.click(screen.getByRole('button', { name: 'Semanal' }));
        const card = screen.getByTestId('technical-signals');
        expect(card).toHaveTextContent('Últimas 20 semanas cerradas');
        expect(card).not.toHaveTextContent('26 semanas');
    });

    it('con más velas que la ventana se queda en 63 (nominal)', () => {
        render(<TechnicalSignalsCard bars={SINE} today={TODAY} />);
        expect(screen.getByTestId('technical-signals')).toHaveTextContent('Últimas 63 sesiones cerradas');
    });
});


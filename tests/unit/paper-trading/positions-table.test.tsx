import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { PositionsTable } from '@/components/paper-trading/PositionsTable';
import type { DemoPositionView } from '@/components/paper-trading/submit';
import type { DemoValuation, ValuedPosition } from '@/lib/market/demo-valuation';

const position = (patch: Partial<DemoPositionView> = {}): DemoPositionView => ({
    instrumentKey: 'A:ASTS', name: 'AST SpaceMobile', kind: 'accion', currency: 'USD',
    quantity: 3, avgCost: 10, realizedPnl: 0, optionExpiry: null, optionBadge: null, ...patch,
});

const valuedRow = (patch: Partial<ValuedPosition> = {}): ValuedPosition => ({
    instrumentKey: 'A:ASTS', name: 'AST SpaceMobile', kind: 'accion', currency: 'USD',
    quantity: 3, status: 'valorada', price: 12, marketValue: 36, unrealizedPnl: 6,
    unrealizedPct: 20, avgCost: 10, currencyBasis: 'finnhub-listado', quoteLabel: 'Finnhub 12:00', note: null, ...patch,
});

const valuation = (rows: ValuedPosition[]): DemoValuation => ({
    rows, totals: [], coverage: { valued: rows.length, total: rows.length },
});

const view = (locale: 'es' | 'en', positions: DemoPositionView[], val?: DemoValuation) =>
    render(<LocaleProvider locale={locale}><PositionsTable positions={positions} valuation={val} /></LocaleProvider>);

describe('PositionsTable: estados que no son la fila feliz', () => {
    it('sin posiciones declara el estado vacío con salida al panel de registro', () => {
        view('es', []);
        expect(screen.getByText('Sin posiciones abiertas')).toBeTruthy();
        expect(screen.getByText('Las compras que registres aparecerán aquí.')).toBeTruthy();
        expect(screen.getByText('Registrar operación')).toBeTruthy();
    });

    it('opción vencida: badge con la fecha civil del contrato, sin crear Date (es)', () => {
        view('es', [position({ kind: 'opcion', instrumentKey: 'O:ASTS 2026-01-16 C 10', optionBadge: 'vencida', optionExpiry: '2026-01-16' })]);
        expect(screen.getByText('Vencida el 16/01/2026')).toBeTruthy();
        expect(screen.getByText('Qué significa')).toBeTruthy();
        expect(screen.getByText(/El libro no ejerce ni expira posiciones automáticamente/)).toBeTruthy();
    });

    it('opción vencida en inglés: fecha mm/dd/yyyy, nunca cambiada de día por la zona horaria', () => {
        view('en', [position({ kind: 'opcion', instrumentKey: 'O:ASTS 2026-01-16 C 10', optionBadge: 'vencida', optionExpiry: '2026-01-16' })]);
        expect(screen.getByText('Expired on 01/16/2026')).toBeTruthy();
    });

    it('opción que vence hoy: aviso visible con la fecha del contrato', () => {
        view('es', [position({ kind: 'opcion', instrumentKey: 'O:ASTS 2026-01-16 C 10', optionBadge: 'vence-hoy', optionExpiry: '2026-01-16' })]);
        expect(screen.getByText(/Vence hoy \(16\/01\/2026, fecha del contrato\)/)).toBeTruthy();
    });

    it('valoración N/D: el motivo va en un expandible nativo, no solo en un tooltip', () => {
        const row = valuedRow({ status: 'sin-cotizacion', price: null, marketValue: null, unrealizedPnl: null, unrealizedPct: null, note: 'Sin cotización en Finnhub.', quoteLabel: null });
        view('es', [position()], valuation([row]));
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
        expect(screen.getByText('Motivo')).toBeTruthy();
        expect(screen.getByText('Sin cotización en Finnhub.')).toBeTruthy();
        expect(screen.getByText(/Valor actual: N\/D\. Sin cotización en Finnhub\./)).toBeTruthy();
    });

    it('fila valorada con aviso de dato envejecido: la nota se pinta en ámbar y el % se muestra', () => {
        const row = valuedRow({ note: 'Prima con más de 1 día hábil.' });
        view('es', [position()], valuation([row]));
        // La nota y el % se pintan dos veces: celda de escritorio y versión móvil (md:hidden es solo CSS).
        expect(screen.getAllByText('Prima con más de 1 día hábil.')).toHaveLength(2);
        expect(screen.getAllByText(/20 %/)).toHaveLength(2);
        expect(screen.getByText(/Valor .*PyG no realizada/)).toBeTruthy();
    });

    it('fila valorada sin % (coste 0): no se inventa el porcentaje', () => {
        const row = valuedRow({ unrealizedPct: null });
        view('es', [position()], valuation([row]));
        expect(screen.queryByText(/20 %/)).toBeNull();
        expect(screen.queryByText(/\(20 %\)/)).toBeNull();
    });

    it('valoración presente pero sin fila para la posición: N/D declarado, nunca un hueco', () => {
        view('es', [position()], valuation([]));
        expect(screen.getAllByText(/Sin valoración\./)).toHaveLength(2);
        expect(screen.getAllByText('N/D').length).toBeGreaterThan(0);
    });

    it('N/D con etiqueta de fuente: la etiqueta viaja con el motivo (escritorio y móvil)', () => {
        const row = valuedRow({ status: 'sin-cotizacion', price: null, marketValue: null, unrealizedPnl: null, unrealizedPct: null, note: 'Finnhub sin dato.', quoteLabel: 'Cierre Yahoo' });
        view('es', [position()], valuation([row]));
        expect(screen.getAllByText(/Cierre Yahoo/)).toHaveLength(2);
    });

    it('fila valorada con PyG negativa o nula: tono rojo o neutro, nunca verde; sin etiqueta no se inventa', () => {
        const down = valuedRow({ instrumentKey: 'A:DOWN', name: 'Down', marketValue: 8, unrealizedPnl: -2, unrealizedPct: -20, quoteLabel: null });
        const flat = valuedRow({ instrumentKey: 'A:FLAT', name: 'Flat', marketValue: 10, unrealizedPnl: null, unrealizedPct: null, quoteLabel: null });
        view('es', [position({ instrumentKey: 'A:DOWN', name: 'Down' }), position({ instrumentKey: 'A:FLAT', name: 'Flat' })], valuation([down, flat]));
        const cell = (name: string) => screen.getByText(name).closest('tr')!;
        expect(cell('Down').querySelector('.text-red-400')).toBeTruthy();
        expect(cell('Flat').querySelector('.text-gray-400')).toBeTruthy();
        expect(cell('Flat').querySelector('.text-teal-300')).toBeNull();
        expect(cell('Flat').querySelector('.text-red-400')).toBeNull();
    });

    it('realizado positivo, negativo y cero llevan tonos distintos', () => {
        view('es', [
            position({ instrumentKey: 'A:UP', name: 'Up', realizedPnl: 5 }),
            position({ instrumentKey: 'A:DOWN', name: 'Down', realizedPnl: -5 }),
            position({ instrumentKey: 'A:FLAT', name: 'Flat', realizedPnl: 0 }),
        ]);
        const cell = (name: string) => screen.getByText(name).closest('tr')!.querySelector('td:last-child')!;
        expect(cell('Up').className).toContain('text-teal-300');
        expect(cell('Down').className).toContain('text-red-400');
        expect(cell('Flat').className).toContain('text-gray-400');
    });
});